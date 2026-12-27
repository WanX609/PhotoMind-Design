"""Horizontal Chinese/Latin layout. Shape once per run, draw the same outlines everywhere."""

import os
import re
import sys
import unicodedata
from functools import lru_cache
from hashlib import sha256
from itertools import accumulate, groupby, pairwise
from pathlib import Path

import skia
import uharfbuzz as hb
from uniseg.graphemecluster import grapheme_clusters
from uniseg.linebreak import line_break_boundaries

_PREFERRED = (
    "msyh.ttc",
    "NotoSansSC-VF.ttf",
    "NotoSansCJK-Regular.ttc",
    "NotoSansCJKsc-Regular.otf",
    "PingFang.ttc",
    "STHeiti Medium.ttc",
    "wqy-zenhei.ttc",
    "DejaVuSans.ttf",
    "Arial.ttf",
    "LiberationSans-Regular.ttf",
)


def _roots():
    if sys.platform == "win32":
        yield Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        if "LOCALAPPDATA" in os.environ:
            yield Path(os.environ["LOCALAPPDATA"]) / "Microsoft/Windows/Fonts"
    elif sys.platform == "darwin":
        yield from (
            Path("/System/Library/Fonts"),
            Path("/Library/Fonts"),
            Path.home() / "Library/Fonts",
        )
    else:
        yield from (
            Path("/usr/share/fonts"),
            Path("/usr/local/share/fonts"),
            Path.home() / ".local/share/fonts",
            Path.home() / ".fonts",
        )


@lru_cache(maxsize=1)
def _index():
    paths = {}
    for root in _roots():
        for path in sorted(root.rglob("*")):
            if path.suffix.lower() in {".ttf", ".otf", ".ttc", ".otc"} and path.is_file():
                paths.setdefault(path.name.casefold(), path)
    return paths


def fonts():
    """Return installed font filenames. A project cannot specify a filesystem path."""
    return sorted((path.name for path in _index().values()), key=str.casefold)


def default_font():
    index = _index()
    for name in _PREFERRED:
        if name.casefold() in index:
            return index[name.casefold()].name
    if not index:
        raise ValueError("No installed OpenType fonts found")
    return fonts()[0]


@lru_cache(maxsize=8)
def _face(path, mtime_ns, size):
    # Modification time and size invalidate the cache when a font is replaced.
    face = hb.Face(hb.Blob.from_file_path(str(path)))
    if not face.glyph_count:
        raise ValueError(f"Invalid font: {path.name}")
    return face


def _load(name):
    path = _index().get(name.casefold())
    if not path:
        raise ValueError(f"Font unavailable: {name}")
    stat = path.stat()
    return _face(path, stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=8)
def _fingerprint(face):
    return sha256(face.blob.data).hexdigest()


def font_hash(name):
    return _fingerprint(_load(name))


def _font_stack(node):
    name = node.get("font") or default_font()
    if "font_hash" in node and node["font_hash"] != font_hash(name):
        raise ValueError(f"Font fingerprint mismatch: {name}")
    fallbacks = node.get("fallback", [default_font()])
    files = {}
    for key in dict.fromkeys(item.casefold() for item in [name, *fallbacks]):
        font = hb.Font(_load(key))
        font.scale = (node["size"] * 64,) * 2
        for axis in font.face.axis_infos:
            if axis.tag == "wght":
                weight = max(axis.min_value, min(node.get("weight", 400), axis.max_value))
                font.set_variations({"wght": weight})
        files[font] = _index()[key].name
    return files


# HarfBuzz draws with a positive-up baseline in 1/64 px. Keep those exact
# advances and outlines, including variation axes and OpenType substitutions.
_DRAW = hb.DrawFuncs()
_DRAW.set_move_to_func(lambda x, y, p: p.moveTo(x / 64, -y / 64))
_DRAW.set_line_to_func(lambda x, y, p: p.lineTo(x / 64, -y / 64))
_DRAW.set_quadratic_to_func(lambda a, b, x, y, p: p.quadTo(a / 64, -b / 64, x / 64, -y / 64))
_DRAW.set_cubic_to_func(
    lambda a, b, c, d, x, y, p: p.cubicTo(a / 64, -b / 64, c / 64, -d / 64, x / 64, -y / 64)
)
_DRAW.set_close_path_func(lambda p: p.close())


def _shape(text, stack, tracking):
    def run_key(cluster):
        points = [ord(c) for c in cluster if c not in "\u200d\ufe0e\ufe0f"]
        font = next((f for f in stack if all(f.get_nominal_glyph(i) for i in points)), stack[0])
        return font, unicodedata.east_asian_width(cluster[0]) in ("W", "F")

    start = 0
    for (font, east), clusters in groupby(grapheme_clusters(text), key=run_key):
        run = "".join(clusters)
        buffer = hb.Buffer()
        buffer.add_str(run)
        # Preserve joiners during shaping, without tracking to invisible spaces.
        buffer.flags = hb.BufferFlags.REMOVE_DEFAULT_IGNORABLES
        buffer.guess_segment_properties()
        buffer.language = "zh-cn" if east else "en"
        hb.shape(font, buffer, {"liga": False, "clig": False} if tracking else None)
        infos = buffer.glyph_infos
        for i, (info, pos) in enumerate(zip(infos, buffer.glyph_positions)):
            last = i + 1 == len(infos) or infos[i + 1].cluster != info.cluster
            advance = pos.x_advance / 64 + (tracking if last else 0)
            yield (
                start + info.cluster,
                font,
                info.codepoint,
                pos.x_offset / 64,
                -pos.y_offset / 64,
                advance,
            )
        start += len(run)


def _wrap(paragraph, stack, tracking, width):
    # Use prefix sums instead of repeatedly shaping every growing candidate.
    widths = [0.0] * len(paragraph)
    for cluster, *_, advance in _shape(paragraph, stack, tracking):
        widths[cluster] += advance
    prefix = list(accumulate(widths, initial=0))

    def fits(start, end):
        return prefix[end] - prefix[start] - tracking <= width + 0.001

    # Each break stores the start of the next line and the end of visible text.
    breaks = [(0, 0)]
    emergency = set()
    previous = 0
    for end in line_break_boundaries(paragraph):
        trim = end
        while trim > previous and paragraph[trim - 1] == " ":
            trim -= 1
        if not fits(previous, trim):
            # Emergency breaks only inside an overlong word. Keep closing marks,
            # NBSP, combining sequences and emoji joined to their neighbours.
            pos = previous
            last = ""
            for unit in grapheme_clusters(paragraph[previous:trim]):
                if last and last[0].isalnum() and unit[0].isalnum():
                    breaks.append((pos, pos))
                    emergency.add(len(breaks) - 1)
                last = unit
                pos += len(unit)
        breaks.append((end, trim))
        previous = end

    def line(start, end):
        return paragraph[breaks[start][0] : breaks[end][1]]

    def check_edge(start, end):
        if start not in emergency and end not in emergency:
            return True
        # A cut can remove pair kerning, split a ligature, or expose an
        # overhanging final glyph. Check both advance and ink before accepting.
        pen = 0
        left, right = float("inf"), float("-inf")
        for _, font, gid, dx, _, advance in _shape(line(start, end), stack, tracking):
            bounds = font.get_glyph_extents(gid)
            if bounds and bounds.width:
                x = pen + dx + bounds.x_bearing / 64
                left = min(left, x)
                right = max(right, x + bounds.width / 64)
            pen += advance
        return max(pen - tracking, right - left) <= width + 0.001

    cuts = [0]
    last_break = len(breaks) - 1
    while cuts[-1] < last_break:
        start = cuts[-1]
        end = start + 1
        while end < last_break and fits(breaks[start][0], breaks[end + 1][1]):
            end += 1
        while end > start + 1 and not check_edge(start, end):
            end -= 1
        cuts.append(end)
    # Avoid a single trailing character when the preceding line can lend a
    # breakable unit without leaving a singleton of its own.
    if len(cuts) >= 3 and cuts[-2] - cuts[-3] >= 3:
        tail = line(cuts[-2], last_break)
        candidate = cuts[-2] - 1
        if (
            len(list(grapheme_clusters(tail))) == 1
            and fits(breaks[candidate][0], len(paragraph))
            and check_edge(cuts[-3], candidate)
            and check_edge(candidate, last_break)
        ):
            cuts[-2] = candidate
    for start, end in pairwise(cuts):
        yield line(start, end)


def _lines(text, stack, tracking, width, wrap):
    for paragraph in re.split(r"\r\n|[\r\n\v\f\x85\u2028\u2029]", text):
        paragraph = paragraph.expandtabs(4)
        if wrap:
            # Breakable spaces alone must never introduce another empty line.
            paragraph = paragraph.strip(" ")
        if not wrap or not paragraph:
            yield paragraph
        else:
            yield from _wrap(paragraph, stack, tracking, width)


def _layout(node, margin, metrics=None):
    _, _, w, h = node["box"]
    usable = w - 2 * margin
    files = _font_stack(node)
    stack = tuple(files)
    tracking = node.get("tracking", 0)
    step = node.get("line_height", node["size"] * 1.2)
    align = {"left": 0, "center": 0.5, "right": 1}[node.get("align", "left")]
    issues, glyphs, rows = set(), {}, []
    baseline = None
    lines = _lines(node["text"], stack, tracking, usable, node.get("wrap", True))
    for i, line in enumerate(lines):
        path = skia.Path()
        pen = 0
        missing, used = set(), {}
        for cluster, font, gid, dx, dy, advance in _shape(line, stack, tracking):
            if not gid:
                issues.add("missing-glyph")
                missing.add(cluster)
            if metrics is not None:
                used[files[font]] = font
            if (font, gid) not in glyphs:
                outline = skia.Path()
                font.draw_glyph(gid, _DRAW, outline)
                glyphs[font, gid] = outline
            path.addPath(glyphs[font, gid], pen + dx, dy)
            pen += advance
        advance = pen - tracking if line and (pen or not path.isEmpty()) else 0
        if metrics is not None:
            absent = []
            if missing:
                pos = 0
                for unit in grapheme_clusters(line):
                    if pos in missing:
                        absent.append(unit)
                    pos += len(unit)
            metrics.append(
                {
                    "text": line,
                    "advance": advance,
                    "ink": None,
                    "fonts": list(used),
                    "weights": {k: f.get_style_value(hb.StyleTag.WEIGHT) for k, f in used.items()},
                    "missing": absent,
                }
            )
        if i * step >= h:
            issues.add("overflow")
        if path.isEmpty():
            rows.append(None)
            continue
        ink = path.computeTightBounds()
        if baseline is None:
            baseline = margin - ink.top()
        # Keep the user's exact baseline spacing. A taller fallback on a later
        # line can extend above the initial cap height; shift the whole block.
        baseline = max(baseline, margin - ink.top() - i * step)
        x = margin + align * (usable - ink.width()) - ink.left()
        rows.append((path, ink, x))
        if max(ink.width(), advance) > usable + 0.001:
            issues.add("overflow")

    paths = []
    bottom = None
    for i, row in enumerate(rows):
        y = (baseline if baseline is not None else margin) + i * step
        if metrics is not None:
            metrics[i]["baseline"] = y
        if row is None:
            continue
        path, ink, x = row
        if bottom is not None and ink.top() + y - margin < bottom - 0.001:
            issues.add("line-overlap")
        bottom = ink.bottom() + y + margin
        if bottom > h + 0.001:
            issues.add("overflow")
        path.offset(x, y)
        if metrics is not None:
            metrics[i]["ink"] = list(path.computeTightBounds())
        paths.append(path)
    return paths, sorted(issues)


def outlines(node, margin):
    """Return local paths and pre-clip issues, preserving explicit blank lines."""
    return _layout(node, margin)


def measure(node):
    """Inspect a resolved text object, in local px. Ink excludes the stroke and clipping."""
    if node.get("type") != "text":
        raise ValueError("Expected a text object")
    margin = node.get("stroke_width", 1) / 2 if node.get("stroke", "none") != "none" else 0
    lines = []
    _, issues = _layout(node, margin, lines)
    return {"lines": lines, "issues": issues}
