"""Bounded, deterministic template resolution. Document values never select files."""

import math
import re
from copy import deepcopy

_NAME = re.compile(r"[a-zA-Z][a-zA-Z0-9_-]{0,63}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_COMMON = {"id", "type", "board", "box", "component", "pin", "locked", "role", "allow"}
_PAINT = {"fill", "stroke", "stroke_width"}
_ATTRS = {
    "image": {"asset", "fit", "focus"},
    "rect": _PAINT | {"radius"},
    "ellipse": _PAINT,
    "text": _PAINT
    | {
        "font",
        "font_hash",
        "size",
        "text",
        "tracking",
        "weight",
        "fallback",
        "wrap",
        "align",
        "line_height",
    },
    "path": _PAINT | {"commands"},
}


def require(value, message):
    if not value:
        raise ValueError(message)


def name(value):
    require(isinstance(value, str) and _NAME.fullmatch(value), f"Invalid ID: {value!r}")
    return value


def _fields(obj, allowed, context):
    require(type(obj) is dict, f"Expected {context} object")
    extra = obj.keys() - allowed
    require(not extra, f"Unexpected {context} fields: {extra}")


def _number(value, low, high, integer=False):
    types = (int,) if integer else (float, int)
    require(
        type(value) in types and low <= value <= high and math.isfinite(value),
        f"Expected number in [{low}, {high}]",
    )
    return value


def _array(values, size):
    require(type(values) is list and len(values) == size, f"Expected {size} values")
    return values


def _font(value):
    require(
        type(value) is str and 0 < len(value) <= 128 and not set(value) & set("/\\:\0"),
        "Expected installed font filename",
    )


def _node(row):
    key = name(row.get("id"))
    kind = row.get("type")
    require(kind in _ATTRS, f"{key}: unknown type")
    _fields(row, _COMMON | _ATTRS[kind], key)
    x, y, w, h = _array(row.get("box"), 4)
    for value in (x, y):
        _number(value, -32768, 32768, True)
    for value in (w, h):
        _number(value, 1, 8192, True)
    require(type(row.get("locked", False)) is bool, f"{key}: invalid lock")
    require(type(row.get("role", "")) is str and len(row.get("role", "")) <= 128, "Invalid role")
    allow = row.get("allow", [])
    require(
        allow == "*"
        or (isinstance(allow, list) and len(allow) <= 512 and all(name(item) for item in allow)),
        "Invalid overlap exceptions",
    )
    if kind == "image":
        require(
            type(row.get("asset")) is str and _DIGEST.fullmatch(row["asset"]),
            f"{key}: supply an image via images",
        )
        require(row.get("fit", "cover") in ("cover", "contain", "stretch"), "Invalid fit")
        for value in _array(row.get("focus", [0.5, 0.5]), 2):
            _number(value, 0, 1)
        return
    for prop in ("fill", "stroke"):
        color = row.get(prop, "none")
        require(
            color == "none" or (type(color) is str and re.fullmatch("#[0-9a-fA-F]{6}", color)),
            f"{key}: expected #RRGGBB or none",
        )
    _number(row.get("stroke_width", 1), 0, min(w, h))
    if kind == "text":
        require(type(row.get("text")) is str and len(row["text"]) <= 4096, "Invalid text")
        _number(row.get("size"), 1, 2048, True)
        _number(row.get("line_height", 1), 1, 8192)
        _number(row.get("weight", 400), 1, 1000, True)
        _number(row.get("tracking", 0), -2048, 2048)
        require(type(row.get("wrap", True)) is bool, "Invalid wrap")
        require(row.get("align", "left") in ("left", "center", "right"), "Invalid align")
        if "font" in row:
            _font(row["font"])
        if "font_hash" in row:
            require(_DIGEST.fullmatch(row["font_hash"]), "Invalid font digest")
        fallback = row.get("fallback", [])
        require(type(fallback) is list and len(fallback) <= 8, "Invalid font stack")
        for item in fallback:
            _font(item)
    elif kind == "rect":
        _number(row.get("radius", 0), 0, 8192)
    elif kind == "path":
        ops = row.get("commands")
        require(type(ops) is list and 1 <= len(ops) <= 4096, "Invalid path")
        for op in ops:
            require(
                type(op) is list
                and op
                and len(op) == {"M": 3, "L": 3, "Q": 5, "C": 7, "Z": 1}.get(op[0]),
                "Invalid path command",
            )
            for value in op[1:]:
                _number(value, -65536, 65536)
        require(ops[0][0] == "M", "Path must start with M")


def boards(template):
    _fields(template, {"boards", "nodes", "components", "ppi"}, "template")
    _number(template.get("ppi", 72), 1, 12000, True)
    pages = template.get("boards")
    require(type(pages) is list and 1 <= len(pages) <= 32, "Expected 1–32 boards")
    offsets = {}
    width = height = 0
    for page in pages:
        _fields(page, {"id", "width", "height", "grid"}, "board")
        key = name(page.get("id"))
        require(key not in offsets, "Duplicate board")
        w = _number(page.get("width"), 1, 8192, True)
        h = _number(page.get("height"), 1, 8192, True)
        grid = page.get("grid", {})
        _fields(grid, {"columns", "margin", "gutter"}, "grid")
        count = _number(grid.get("columns", 1), 1, 128, True)
        margin = _number(grid.get("margin", 0), 0, w, True)
        gutter = _number(grid.get("gutter", 0), 0, w, True)
        require(w - 2 * margin - (count - 1) * gutter >= count, "Empty columns")
        offsets[key] = (width, w, h)
        width += w
        height = max(height, h)
    require(width <= 8192 and width * height <= 16_000_000, "Sheet exceeds 8192 px or 16 MP")
    return offsets, (width, height)


def _pin(row, parent, grid):
    pin = row["pin"]
    _fields(pin, {"to", "x", "y", "dx", "dy", "column", "span"}, "pin")
    x, y, w, h = row["box"]
    left, top, width, height = parent
    if "column" in pin:
        require(not {"to", "x", "dx"} & pin.keys(), "Column position conflicts with x anchor")
        count = grid.get("columns", 1)
        margin, gutter = grid.get("margin", 0), grid.get("gutter", 0)
        start = _number(pin["column"], 1, count, True) - 1
        span = _number(pin.get("span", 1), 1, count - start, True)
        step = (width - 2 * margin + gutter) / count
        x = margin + round(start * step)
        w = margin + round((start + span) * step) - gutter - x
    elif "x" in pin:
        choices = {
            "left": left,
            "center": left + (width - w) // 2,
            "right": left + width - w,
            "after": left + width,
            "before": left - w,
        }
        require(pin["x"] in choices, "Invalid horizontal anchor")
        x = choices[pin["x"]] + _number(pin.get("dx", 0), -8192, 8192, True)
    if "y" in pin:
        choices = {
            "top": top,
            "center": top + (height - h) // 2,
            "bottom": top + height - h,
            "after": top + height,
            "before": top - h,
        }
        require(pin["y"] in choices, "Invalid vertical anchor")
        y = choices[pin["y"]] + _number(pin.get("dy", 0), -8192, 8192, True)
    require(
        ("dx" not in pin or "x" in pin)
        and ("dy" not in pin or "y" in pin)
        and ("span" not in pin or "column" in pin),
        "Orphan pin offset",
    )
    row["box"] = [x, y, w, h]


def resolve(template):
    """Return paint order after resolving master fields and acyclic anchors."""
    positions, _ = boards(template)
    grids = {b["id"]: b.get("grid", {}) for b in template["boards"]}
    components = template.get("components", {})
    require(type(components) is dict and len(components) <= 128, "Invalid components")
    for key, master in components.items():
        name(key)
        require(
            type(master) is dict and not {"id", "board", "component"} & master.keys(),
            "Invalid component",
        )
        require(master.get("type") in _ATTRS, "Components need a type")
        _fields(master, (_COMMON | _ATTRS[master["type"]]) - {"id", "board", "component"}, key)
    rows = template.get("nodes")
    require(type(rows) is list and 1 <= len(rows) <= 512, "Expected 1–512 nodes")
    nodes = {}
    for raw in rows:
        require(type(raw) is dict, "Invalid object")
        master = components[name(raw["component"])] if "component" in raw else {}
        require("type" not in master or "type" not in raw, "Cannot override component type")
        node = deepcopy({**master, **raw})
        node.setdefault("board", next(iter(positions)))
        require(node["board"] in positions, "Unknown board")
        _node(node)
        require(node["id"] not in nodes, "Duplicate object ID")
        nodes[node["id"]] = node

    resolved = set()

    def place(key, depth=0):
        require(depth < 64, "Pin cycle or chain too deep")
        row = nodes[key]
        if key in resolved:
            return row["box"]
        _, width, height = positions[row["board"]]
        if "pin" in row:
            require(type(row["pin"]) is dict, "Invalid pin")
            target = row["pin"].get("to")
            if target is not None:
                require(
                    target in nodes and nodes[target]["board"] == row["board"],
                    f"{key}: missing or cross-board anchor",
                )
                parent = place(target, depth + 1)
            else:
                parent = [0, 0, width, height]
            _pin(row, parent, grids[row["board"]])
        x, y, w, h = row["box"]
        require(x >= 0 and y >= 0 and x + w <= width and y + h <= height, f"{key}: outside board")
        resolved.add(key)
        return row["box"]

    area = sum(w * h for _, _, w, h in map(place, nodes))
    require(area <= 64_000_000, "Object pixel budget exceeded")
    return nodes


def intersections(nodes):
    """Sweep by left edge within each board. Touching edges are allowed."""
    active = []
    for row in sorted(nodes, key=lambda n: (n["board"], n["box"][0])):
        if row.get("allow") == "*":
            continue
        x, y, _, h = row["box"]
        active = [n for n in active if n["board"] == row["board"] and n["box"][0] + n["box"][2] > x]
        for other in active:
            _, top, _, height = other["box"]
            if (
                y < top + height
                and top < y + h
                and row["id"] not in other.get("allow", [])
                and other["id"] not in row.get("allow", [])
            ):
                yield {"code": "overlap", "id": row["id"], "other": other["id"]}
        active.append(row)
