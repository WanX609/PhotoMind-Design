"""A revision binds source objects, normalized assets and ordinary PhotoMind layers."""

import json
import re
import sqlite3
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from impasto import Canvas, ConflictError
from impasto.files import publish
from PIL import Image, ImageOps

from .layout import boards, intersections, name, require, resolve

SOURCE = "studio.design"
PREFIX = SOURCE + ".asset-"
LIMIT = 16 << 20
DEFAULT_CACHE_MB = 64


class PreflightError(ValueError):
    def __init__(self, issues):
        super().__init__("Design preflight failed")
        self.issues = issues


def _issues(nodes, records):
    problems = list(intersections(nodes.values()))
    for key, record in records.items():
        problems.extend({"id": key, "code": code} for code in record["issues"])
    return problems


def _encode(value):
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")


def _load(data):
    require(data, "No editable design in this revision")
    require(len(data) <= 2 << 20, "Design metadata exceeds 2 MiB")
    doc = json.loads(data)
    require(type(doc) is dict and doc.get("schema") == 1, "Unsupported design schema")
    scene = doc["template"]
    nodes = resolve(scene)
    records = doc["records"]
    require(type(records) is dict and records.keys() == nodes.keys(), "Invalid layer index")
    require(len({r["layer"] for r in records.values()}) == len(records), "Duplicate layer binding")
    for record in records.values():
        require(
            all(type(record[k]) is str for k in ("layer", "mark", "pixels"))
            and type(record["issues"]) is list
            and all(type(code) is str for code in record["issues"]),
            "Invalid design record",
        )
    return scene, nodes, records


def _photo(data):
    require(type(data) is bytes and 0 < len(data) <= LIMIT, "Missing image or exceeds 16 MiB")
    image = Image.open(BytesIO(data), formats=("PNG", "JPEG", "WEBP"))
    require(
        image.width * image.height <= 32_000_000
        and max(image.size) <= 16384
        and not getattr(image, "is_animated", False),
        "Expected still image up to 32 MP",
    )
    return image


def _import(path):
    with Path(path).open("rb") as f:
        data = f.read(LIMIT + 1)
    with _photo(data) as source:
        im = ImageOps.exif_transpose(source)
        if source.info.get("icc_profile"):
            from impasto.profiles import display_rgba

            im = display_rgba(im)
        output = BytesIO()
        im = im.convert("RGBA" if im.has_transparency_data else "RGB")
        im.save(output, "PNG", compress_level=3)
        require(output.tell() <= LIMIT, "Normalized image exceeds 16 MiB")
        return output.getvalue()


def _place_images(scene, images):
    """Only explicit caller arguments can open files. Never follow a project path."""
    inputs = {}
    require(images is None or isinstance(images, dict), "Expected alias to image path mapping")
    for alias, path in (images or {}).items():
        name(alias)
        require(not re.fullmatch("[a-f0-9]{64}", alias), "Image digest reserved")
        data = _import(path)
        digest = sha256(data).hexdigest()
        inputs[alias] = (digest, data)
        require(sum(len(item[1]) for item in inputs.values()) <= 64 << 20, "Image budget exceeded")
    used = set()
    for row in [*scene.get("components", {}).values(), *scene["nodes"]]:
        if "asset" in row and row["asset"] in inputs:
            used.add(row["asset"])
            row["asset"] = inputs[row["asset"]][0]
    require(used == inputs.keys(), "Unused image arguments")
    return dict(inputs.values())


def _assets(scene):
    result = set()
    for row in [*scene["nodes"], *scene.get("components", {}).values()]:
        if "asset" in row:
            digest = row["asset"]
            require(
                type(digest) is str and re.fullmatch("[a-f0-9]{64}", digest),
                "Expected an embedded image reference",
            )
            result.add(digest)
    return result


def _bounds(node, positions):
    x, y, w, h = node["box"]
    x += positions[node["board"]][0]
    return x, y, x + w, y + h


def _pixels(canvas, layer, bounds):
    return sha256(canvas.image(bounds, layer=layer).tobytes()).hexdigest()


def _summary(version, scene, rows, records, only=None):
    keys = list(rows) if only is None else [only]
    return {
        "revision": version,
        "boards": scene["boards"],
        "objects": [
            {**rows[key], "issues": records[key]["issues"]}
            if only
            else {
                k: v
                for k, v in rows[key].items()
                if k in ("id", "board", "type", "box", "role", "locked", "component", "text", "pin")
            }
            for key in keys
        ],
    }


def _assign(row, fields):
    require(
        type(fields) is dict and not {"id", "type", "board", "component"} & fields.keys(),
        "Cannot patch object identity, type, board or component",
    )
    for prop, value in fields.items():
        if value is None:
            row.pop(prop, None)  # remove an override
        else:
            row[prop] = deepcopy(value)
    if "font" in fields and "font_hash" not in fields:
        row.pop("font_hash", None)


class Design:
    """Use create or open. Every accepted patch commits once and saves to the same file."""

    @classmethod
    def create(cls, path, template, *, images=None, strict=False, cache_mb=DEFAULT_CACHE_MB):
        scene = deepcopy(template)
        _, size = boards(scene)
        require(not Path(path).exists(), "Choose a new project path")
        canvas = Canvas(*size, ppi=scene.get("ppi", 72), cache_mb=cache_mb)
        instance = cls(path, canvas)
        instance._commit(scene, images, "Create design", base=canvas.version, strict=strict)
        return instance

    @classmethod
    def open(cls, path, *, cache_mb=DEFAULT_CACHE_MB):
        canvas = Canvas.open(path, cache_mb=cache_mb)
        obj = cls(path, canvas)
        obj._read()
        return obj

    @staticmethod
    def info(path, *, only=None):
        """One indexed read. Does not load painting history, fonts, or any asset."""
        version, data = Canvas.peek_attachment(path, SOURCE)
        return _summary(version, *_load(data), only)

    def __init__(self, path, canvas):
        self.path = Path(path).resolve() if path is not None else None
        self.canvas = canvas
        self._scene, self._rows, self._records = {}, {}, {}
        self.version = canvas.version

    def _read(self):
        scene, nodes, records = _load(self.canvas.attachment(SOURCE))
        self._positions, size = boards(scene)
        require(
            size == self.canvas.size and self.canvas.ppi == scene.get("ppi", 72),
            "Native sheet settings changed. Restore the design revision first.",
        )
        self._scene, self._rows, self._records = scene, nodes, records
        self.version = self.canvas.version

    def _guard(self, base):
        if not base or base != self.version or self.canvas.version != base:
            raise ConflictError("Stale design revision. Reload before editing.")

    def template(self):
        return deepcopy(self._scene)

    def draft(self):
        """Create a detached, editable preview. Its version is never a disk write token."""
        self._guard(self.version)
        instance = type(self)(None, self.canvas.draft())
        instance._read()
        return instance

    def diff(self, since):
        """Describe resolved changes, including indirect layout and component changes."""
        self._guard(self.version)
        old_scene, old, _ = _load(self.canvas.attachment(SOURCE, revision=since))
        changes = []
        for key in dict.fromkeys([*old, *self._rows]):
            before, after = old.get(key, {}), self._rows.get(key, {})
            if before != after:
                changes.append(
                    {
                        "id": key,
                        "board": (after or before)["board"],
                        "fields": sorted(
                            k for k in before.keys() | after.keys() if before.get(k) != after.get(k)
                        ),
                        "before": before.get("box"),
                        "after": after.get("box"),
                    }
                )
        masters, previous = self._scene.get("components", {}), old_scene.get("components", {})
        return {
            "base": since,
            "revision": self.version,
            "objects": changes,
            "components": sorted(
                k for k in masters.keys() | previous.keys() if masters.get(k) != previous.get(k)
            ),
        }

    def nodes(self):
        return deepcopy(list(self._rows.values()))

    def board_size(self, board):
        return self._positions[board][1:]

    def preview(self, board=None, *, object_id=None, max_side=640):
        if object_id is not None:
            bounds = _bounds(self._rows[object_id], self._positions)
        else:
            offset, w, h = self._positions[board or next(iter(self._positions))]
            bounds = (offset, 0, offset + w, h)
        return self.canvas.image(bounds, max_side=max_side)

    def _asset(self, digest):
        data = self.canvas.attachment(PREFIX + digest)
        require(data and sha256(data).hexdigest() == digest, "Missing or altered asset")
        with _photo(data) as image:
            require(image.format == "PNG", "Invalid asset encoding")
        return data

    def _diverged(self, key, layers, *, pixels):
        row, record = self._rows[key], self._records[key]
        layer = record["layer"]
        current = layers.get(layer)
        if (
            not current
            or current["name"] != key
            or current["count"] != 1
            or current["parent"] is not None
            or current["group"]
            or current["mask"]
            or current["locked"]
            or current["clip"]
            or current["alpha_lock"]
            or not current["visible"]
            or current["mode"] != "normal"
            or current["opacity"] != 1
        ):
            return True
        mark = self.canvas.operations(layer)[0]
        bounds = _bounds(row, self._positions)
        return (
            mark["kind"] != "raster"
            or mark["id"] != record["mark"]
            or tuple(mark["bounds"]) != bounds
            or (pixels and _pixels(self.canvas, layer, bounds) != record["pixels"])
        )

    def check(self, *, deep=False):
        layers = {layer["id"]: layer for layer in self.canvas.layers()}
        verified = {k: self._asset(k) for k in _assets(self._scene)} if deep else {}
        issues = _issues(self._rows, self._records)
        for key, record in self._records.items():
            if self._diverged(key, layers, pixels=deep):
                issues.append({"id": key, "code": "native-edit"})
            elif deep:
                from .render import raster

                node = self._rows[key]
                asset = verified[node["asset"]] if node["type"] == "image" else None
                try:
                    tile, warnings = raster(node, asset)
                except ValueError:
                    issues.append({"id": key, "code": "render-unavailable"})
                    continue
                if (
                    sha256(tile.tobytes()).hexdigest() != record["pixels"]
                    or warnings != record["issues"]
                ):
                    issues.append({"id": key, "code": "source-drift"})
        expected = [self._records[key]["layer"] for key in self._rows]
        if list(layers) != expected:
            issues.append({"id": next(iter(self._rows)), "code": "native-stack"})
        return issues

    def apply(
        self,
        changes,
        *,
        base,
        images=None,
        components=None,
        add=(),
        remove=(),
        label="Edit design",
        strict=False,
    ):
        self._guard(base)
        require(
            type(changes) is dict and (components is None or type(components) is dict),
            "Expected a map of object or component patches",
        )
        require(
            type(add) in (list, tuple) and all(type(n) is dict for n in add),
            "Expected an array of new nodes",
        )
        require(
            type(remove) in (list, tuple) and all(type(k) is str for k in remove),
            "Expected an array of object IDs",
        )
        require(type(label) is str and 0 < len(label) <= 256, "Invalid edit label")
        scene = self.template()
        rows = {row["id"]: row for row in scene["nodes"]}
        for key, patch in changes.items():
            _assign(rows[key], patch)
        for key, patch in (components or {}).items():
            _assign(scene["components"][key], patch)
        for key in remove:
            require(key not in changes, "Cannot edit and remove the same object")
            del rows[key]
        for node in add:
            require(node["id"] not in self._rows and node["id"] not in rows, "Duplicate object")
            rows[node["id"]] = deepcopy(node)
        scene["nodes"] = list(rows.values())
        return self._commit(scene, images, label, base=base, strict=strict)

    def _commit(self, scene, images, label, *, base, strict):
        from . import render

        inputs = _place_images(scene, images)
        positions, _ = boards(scene)
        nodes = resolve(scene)
        changed = [k for k in nodes if nodes[k] != self._rows.get(k)]
        removed = self._rows.keys() - nodes.keys()
        touched = [*changed, *sorted(removed)]
        layers = {row["id"]: row for row in self.canvas.layers()}
        for key in touched:
            if key in self._rows:
                old = self._rows[key]
                require(not old.get("locked"), f"{key}: object locked")
                if self._diverged(key, layers, pixels=True):
                    raise ConflictError(f"{key}: native layer changed. Preserve it or undo first.")
        if scene == self._scene:
            if strict and (issues := _issues(nodes, self._records)):
                raise PreflightError(issues)
            return {"revision": self.version, "changed": [], "issues": self.check()}
        records = {k: v for k, v in self._records.items() if k in nodes}
        assets = _assets(scene)
        old_assets = _assets(self._scene) if self._scene else set()
        c = self.canvas
        require(
            all(d in inputs or c.attachment(PREFIX + d) for d in assets), "Missing component asset"
        )
        previous = c.active
        with c.edit(label, base=base):
            for digest in old_assets - assets:
                c.set_attachment(PREFIX + digest, None)
            for digest, data in inputs.items():
                c.set_attachment(PREFIX + digest, data)
            for key in changed:
                node = nodes[key]
                asset = self._asset(node["asset"]) if node["type"] == "image" else None
                pixels, warnings = render.raster(node, asset)
                bounds = _bounds(node, positions)
                if key in records:
                    layer = records[key]["layer"]
                    c.delete(records[key]["mark"])
                else:
                    layer = c.layer(key)
                mark = c.write(pixels, bounds[:2], layer=layer)
                records[key] = {
                    "layer": layer,
                    "mark": mark,
                    "issues": warnings,
                    "pixels": _pixels(c, layer, bounds),
                }
            if not self._scene:
                c.remove_layer(previous)
            for key in removed:
                c.remove_layer(self._records[key]["layer"])
            if self._scene and c.active != previous and previous in {n["id"] for n in c.layers()}:
                c.activate(previous)
            if strict and (issues := _issues(nodes, records)):
                raise PreflightError(issues)
            data = _encode({"schema": 1, "template": scene, "records": records})
            require(len(data) <= 2 << 20, "Design metadata exceeds 2 MiB")
            c.set_attachment(SOURCE, data)
        self._save()
        return {"revision": self.version, "changed": touched, "issues": self.check()}

    def _save(self):
        if self.path is None:
            self._read()
            return
        try:
            # Validate the prospective head before publishing a history move.
            self._read()
            self.canvas.save(self.path)
        except Exception:
            # Never obscure a conflict if the new owner switched to a non-design head.
            if self.path.exists() and self._scene:
                try:
                    self.canvas = Canvas.open(self.path, cache_mb=DEFAULT_CACHE_MB)
                    self._read()
                except (ValueError, KeyError, TypeError, RuntimeError, OSError, sqlite3.Error):
                    self.version = None  # invalidate this session
            raise

    def undo(self, *, base):
        self._guard(base)
        parent = next(r["parent"] for r in self.canvas.history() if r["current"])
        require(
            parent and self.canvas.attachment(SOURCE, revision=parent),
            "Already at the first design revision",
        )
        self.canvas.undo()
        self._save()

    def redo(self, *, base):
        self._guard(base)
        self.canvas.redo()
        self._save()

    def export(self, path, *, board=None):
        target = Path(path)
        require(not target.exists(), "Choose a new output path")
        fmt = target.suffix.lower()
        if fmt == ".psd":
            require(board is None, "PSD exports the entire layered sheet")
            self.canvas.export(target, overwrite=False)
            return
        require(fmt in (".png", ".svg", ".pdf"), "Expected PNG, PSD, SVG or PDF")
        keys = list(self._positions) if board is None else [board]
        require(len(keys) == 1 or fmt == ".pdf", "Select one board for PNG/SVG")
        if fmt == ".png":
            image = self.preview(keys[0], max_side=None)
            publish(target, lambda f: image.save(f, "PNG", dpi=(self.canvas.ppi,) * 2), False)
            return
        from . import render

        require(
            not any(
                i["code"].startswith("native-")
                or i["code"] in ("source-drift", "render-unavailable")
                for i in self.check(deep=True)
            ),
            "Vector output diverges from saved layers. Check fonts or export PNG/PSD.",
        )
        pages = [
            ([n for n in self._rows.values() if n["board"] == key], self.board_size(key))
            for key in keys
        ]
        payload = (
            render.pdf(pages, self.canvas.ppi, self._asset)
            if fmt == ".pdf"
            else render.svg(*pages[0], self._asset)
        )
        publish(target, lambda f: f.write(payload), False)
