"""HTML sources bound to ordinary paint layers. Only put() renders caller-supplied HTML."""

import json
import re
from hashlib import sha256

from impasto import Canvas, ConflictError

from .common import PreflightError, name, require

INDEX = "studio.design.html"
MAX_SOURCE = 16 << 20
_MAX_INDEX = 2 << 20
_PUBLIC = ("layer", "box", "scripts", "paper", "issues")


def _slot(key):
    return INDEX + ".source-" + sha256(key.encode("ascii")).hexdigest()


def _read(canvas, slot):
    if isinstance(canvas, Canvas):
        return canvas.version, canvas.attachment(slot)
    return Canvas.peek_attachment(canvas, slot)


def _bounds(box):
    require(
        type(box) in (list, tuple) and len(box) == 4 and all(type(n) is int for n in box),
        "Expected integer [x, y, width, height]",
    )
    x, y, w, h = box
    require(
        min(x, y) >= 0 and 1 <= w <= 8192 and 1 <= h <= 8192 and w * h <= 16_000_000,
        "Invalid HTML box (maximum 8192 per side and 16 MP)",
    )
    return x, y, x + w, y + h


def _object(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "Duplicate HTML index field")
    return obj


def _check_record(row):
    require(
        type(row) is dict and row.keys() == {*_PUBLIC, "mark", "pixels", "source"},
        "Unexpected HTML layer fields",
    )
    _bounds(row["box"])
    require(
        all(type(row[k]) is str and row[k] for k in ("layer", "mark"))
        and all(
            type(row[k]) is str and re.fullmatch("[a-f0-9]{64}", row[k])
            for k in ("pixels", "source")
        )
        and type(row["scripts"]) is bool
        and type(row["paper"]) is bool
        and (not row["paper"] or row["scripts"])
        and type(row["issues"]) is list
        and all(
            type(issue) is dict
            and type(issue.get("code")) is str
            and all(type(v) is str for v in issue.values())
            for issue in row["issues"]
        ),
        "Invalid HTML layer record",
    )


def _index(canvas):
    revision, data = _read(canvas, INDEX)
    if data is None:
        return revision, {}
    require(len(data) <= _MAX_INDEX, "HTML index exceeds 2 MiB")
    try:
        doc = json.loads(data.decode("utf-8"), object_pairs_hook=_object)
    except RecursionError as exc:
        raise ValueError("Invalid HTML index") from exc
    require(
        type(doc) is dict
        and doc.keys() == {"schema", "records"}
        and type(doc["schema"]) is int
        and doc["schema"] == 1
        and type(doc["records"]) is dict,
        "Unsupported HTML index",
    )
    records = doc["records"]
    for key, row in records.items():
        name(key)
        _check_record(row)
    for field in ("layer", "mark"):
        require(len({r[field] for r in records.values()}) == len(records), "Duplicate HTML binding")
    return revision, records


def _save_index(canvas, records):
    data = None
    if records:
        data = json.dumps(
            {"schema": 1, "records": records},
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        require(len(data) <= _MAX_INDEX, "HTML index exceeds 2 MiB")
    canvas.set_attachment(INDEX, data)


def _summary(key, row):
    return {"id": key, **{k: row[k] for k in _PUBLIC}}


def info(canvas, key: str | None = None) -> dict:
    """List HTML bindings by key. A project path needs just one indexed attachment read."""
    revision, records = _index(canvas)
    keys = sorted(records) if key is None else [name(key)]
    return {"revision": revision, "layers": [_summary(k, records[k]) for k in keys]}


def _stored(canvas, key, row, revision):
    head, data = _read(canvas, _slot(key))
    if head != revision:
        raise ConflictError("Project changed while reading HTML. Reload first.")
    if not data or len(data) > MAX_SOURCE or sha256(data).hexdigest() != row["source"]:
        raise ConflictError("Missing or changed HTML source. Restore the original revision.")
    return data


def source(canvas, key: str) -> str:
    """Read inert UTF-8 source from a canvas or project path. Never launch a browser."""
    return read_source(canvas, key)[1]


def read_source(canvas, key: str) -> tuple[str, str]:
    """Read the revision together with its source so a later put can use that base."""
    revision, records = _index(canvas)
    return revision, _stored(canvas, key, records[name(key)], revision).decode("utf-8")


def _guard(canvas, key, base):
    if not base or base != canvas.version:
        raise ConflictError("Stale HTML revision. Reload before editing.")
    name(key)
    _, records = _index(canvas)
    if key in records:
        _stored(canvas, key, records[key], base)
    elif canvas.attachment(_slot(key)) is not None:
        raise ConflictError("Unindexed HTML attachment already exists")
    return records


def _pixels(canvas, layer, bounds):
    return sha256(canvas.read(bounds, layer=layer)).hexdigest()


def _verify(canvas, row, *, removing=False):
    """Check the unmasked raster, including pixels a native layer mask may hide."""
    layer = row["layer"]
    layers = {item["id"]: item for item in canvas.layers()}
    item = layers.get(layer)
    error = "Native HTML layer changed. Undo or detach it before replacing its content."
    if not item or item["count"] != 1 or item["group"] or "adjustment" in item:
        raise ConflictError(error)
    node = item
    while node:
        if node["locked"] or node["alpha_lock"]:
            raise ConflictError("HTML layer or parent is locked")
        node = layers.get(node["parent"])
    if removing and not item["clip"]:
        siblings = [r for r in layers.values() if r["parent"] == item["parent"]]
        i = siblings.index(item) + 1
        if i < len(siblings) and siblings[i]["clip"]:
            raise ConflictError("Cannot remove the base of a clipping stack")
    op = canvas.operations(layer, details=True)[0]
    bounds = _bounds(row["box"])
    if (
        op["id"] != row["mark"]
        or op["kind"] != "raster"
        or canvas.inspect(op["id"])["args"] != (tuple(row["box"][:2]), tuple(row["box"][2:]), False)
        or op["has_selection"]
        or tuple(op["bounds"]) != bounds
        or bounds[2] > canvas.width
        or bounds[3] > canvas.height
    ):
        raise ConflictError(error)
    raw = canvas
    if item["mask"] or item["opacity"] != 1:
        raw = canvas.draft()
        raw.configure(layer, mask=None, opacity=1)
    if _pixels(raw, layer, bounds) != row["pixels"]:
        raise ConflictError(error)
    return raw


def put(
    canvas: Canvas,
    key: str,
    source: str,
    *,
    base: str,
    box=None,
    above=None,
    below=None,
    scripts=None,
    paper=None,
    strict=False,
    timeout_ms=15000,
    refresh=False,
) -> dict:
    """Insert relative to a native layer or replace one raster in place. Caller saves."""
    records = _guard(canvas, key, base)
    old = records.get(key)
    require(type(source) is str and source.strip(), "Expected nonempty HTML text")
    data = source.encode("utf-8")
    require(len(data) <= MAX_SOURCE, "HTML source exceeds 16 MiB")
    if old:
        for flag, value in (("scripts", scripts), ("paper", paper)):
            require(
                not old[flag] or value is not None,
                f"Specify --{flag} or --no-{flag} when replacing this layer",
            )
    scripts = False if scripts is None else scripts
    paper = False if paper is None else paper
    require(all(type(v) is bool for v in (scripts, paper, strict, refresh)), "Expected booleans")
    require(not paper or scripts, "Paper requires trusted scripts")
    require(type(timeout_ms) is int and 1000 <= timeout_ms <= 120000, "Invalid HTML timeout")
    if above is not None or below is not None:
        require(old is None, "Use Canvas.move_layer to reorder an existing HTML layer")
        require(above is None or below is None, "Choose above or below")
        canvas.layer_id(above if above is not None else below)
    if box is None:
        box = old["box"] if old else (0, 0, *canvas.size)
    bounds = _bounds(box)
    require(bounds[2] <= canvas.width and bounds[3] <= canvas.height, "HTML box outside canvas")
    options = {
        "box": list(box),
        "scripts": scripts,
        "paper": paper,
        "source": sha256(data).hexdigest(),
    }
    raw = _verify(canvas, old) if old else canvas
    if old and not refresh and all(old[k] == v for k, v in options.items()):
        if strict and old["issues"]:
            raise PreflightError(old["issues"])
        return {"revision": base, **_summary(key, old), "changed": False}

    from .browser import render_html

    x, y, w, h = box
    image, issues = render_html(source, w, h, scripts=scripts, paper=paper, timeout_ms=timeout_ms)
    require(image.size == (w, h), "HTML renderer returned unexpected dimensions")
    if strict and issues:
        raise PreflightError(issues)

    previous = canvas.active
    with canvas.edit("Render HTML " + key, base=base), canvas.selection(None):
        if old:
            layer = old["layer"]
            canvas.delete(old["mark"])
        else:
            layer = canvas.layer(key, above=above, below=below)
            canvas.activate(previous)
        mark = canvas.write(image, (x, y), layer=layer)
        if raw is not canvas:
            # Hash the same write without layer styling, leaving the original mask untouched.
            with raw.edit():
                raw.delete(old["mark"])
                raw.write(image, (x, y), layer=layer)
        row = {**options, "layer": layer, "mark": mark, "issues": issues}
        row["pixels"] = _pixels(raw, layer, bounds)
        _check_record(row)
        records[key] = row
        canvas.set_attachment(_slot(key), data)
        _save_index(canvas, records)
    return {"revision": canvas.version, **_summary(key, row), "changed": True}


def remove(canvas: Canvas, key: str, *, base: str, detach=False) -> dict:
    """Drop the binding and source. Detach preserves native paint, including later edits."""
    require(type(detach) is bool, "Expected a boolean detach flag")
    records = _guard(canvas, key, base)
    row = records.pop(key)
    if not detach:
        _verify(canvas, row, removing=True)
    with canvas.edit(("Detach HTML " if detach else "Remove HTML ") + key, base=base):
        if not detach:
            canvas.remove_layer(row["layer"])
        canvas.set_attachment(_slot(key), None)
        _save_index(canvas, records)
    return {"revision": canvas.version, "id": key, "layer": row["layer"], "detached": detach}
