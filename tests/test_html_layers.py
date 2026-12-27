"""Real native painting and revision operations, with a deterministic browser stand-in."""

import json

import pytest
from impasto import Canvas, ConflictError
from PIL import Image

from photomind_design import Design, browser
from photomind_design import html_layers as html
from photomind_design.project import PreflightError

TEXT = "<h1>初稿</h1>"
EDIT = "<h1>二稿</h1>"
BOX = [3, 5, 16, 12]


@pytest.fixture
def calls(monkeypatch):
    calls = []

    def render(source, width, height, **options):
        calls.append((source, width, height, options))
        issues = [{"code": "overflow", "id": "title"}] if source == "warning" else []
        color = "blue" if source == EDIT else "red"
        return Image.new("RGBA", (width, height), color), issues

    monkeypatch.setattr(browser, "render_html", render)
    return calls


@pytest.fixture
def canvas(calls):
    c = Canvas(40, 30)
    c.stroke([(2, 4), (32, 18)], "green", 3)
    c.set_attachment("other.notes", b"keep")
    return c


def put(c, text=TEXT, **opts):
    return html.put(c, "title", text, base=c.version, **opts)


def test_native_order_and_pixels_survive_update_reopen_undo_redo(canvas, calls, tmp_path):
    c = canvas
    bottom = c.active
    top = c.layer("ink")
    c.stroke([(5, 0), (14, 20)], "black", 4)
    before = {k: (c.operations(k), c.image(layer=k).tobytes()) for k in (bottom, top)}
    base = c.version
    first = put(c, box=BOX, below="ink")
    layer = first["layer"]
    assert c.active == top and c.layer_id("title") == layer
    assert [r["id"] for r in c.layers()] == [bottom, layer, top]
    c.undo()
    assert c.version == base and c.attachment_names() == ("other.notes",)
    c.redo()
    assert c.version == first["revision"] and html.source(c, "title") == TEXT
    mask = Image.new("L", c.size)
    mask.paste(255, (3, 5, 10, 17))
    c.configure(layer, name="标题", opacity=0.5, mask=mask, mode="multiply")
    prior = c.layers()
    second = put(c, EDIT)
    assert second["box"] == BOX and second["layer"] == layer
    assert c.layers() == prior and c.active == top and c.attachment("other.notes") == b"keep"
    assert len(c.operations(layer)) == 1
    assert c.sample(4, 6, layer=layer) == (0, 0, 255, 128)
    assert c.sample(15, 6, layer=layer)[3] == 0
    assert before == {k: (c.operations(k), c.image(layer=k).tobytes()) for k in (bottom, top)}
    path = tmp_path / "paint.photomind"
    c.save(path)
    reopened = Canvas.open(path)
    assert html.info(path) == html.info(reopened, "title")
    assert html.source(path, "title") == EDIT
    assert not put(reopened, EDIT)["changed"] and len(calls) == 2
    reopened.undo()
    assert html.source(reopened, "title") == TEXT
    assert reopened.sample(4, 6, layer=layer)[0] == 255
    reopened.redo()
    assert html.source(reopened, "title") == EDIT
    assert reopened.version == second["revision"]
    assert len(calls) == 2


def test_reorder_in_native_group_keeps_identity_after_reopen(canvas, tmp_path):
    c = canvas
    group = c.group("ink group")
    brush = c.layer("brush", parent=group)
    layer = put(c, below=brush, box=BOX)["layer"]
    assert next(row["parent"] for row in c.layers() if row["id"] == layer) == group
    c.move_layer(layer, parent=group, index=1)
    c.configure(layer, name="藏字", visible=False)
    path = tmp_path / "group.photomind"
    c.save(path)
    c = Canvas.open(path)
    prior = c.layers()
    assert [row["id"] for row in prior if row["parent"] == group] == [brush, layer]
    assert put(c, EDIT)["layer"] == layer
    assert c.layers() == prior
    c.configure(group, locked=True)
    with pytest.raises(ConflictError, match="locked"):
        put(c)


def test_update_box_clear_old_pixels_and_remove_only_one_layer(canvas, calls):
    c = canvas
    bottom = c.active
    a = put(c, box=BOX, above=bottom)["layer"]
    b = html.put(c, "badge", EDIT, above=a, base=c.version)["layer"]
    assert [r["id"] for r in c.layers()] == [bottom, a, b]
    assert [r["id"] for r in html.info(c)["layers"]] == ["badge", "title"]
    result = put(c, EDIT, box=(23, 20, 10, 8))
    assert c.sample(4, 6, layer=a)[3] == 0 and c.sample(24, 21, layer=a)[2] == 255
    html.remove(c, "title", base=result["revision"])
    assert [r["id"] for r in c.layers()] == [bottom, b]
    assert html.source(c, "badge") == EDIT
    assert len(c.attachment_names()) == 3
    c.undo()
    assert html.source(c, "title") == EDIT and c.version == result["revision"]
    c.redo()
    html.remove(c, "badge", base=c.version)
    assert c.attachment_names() == ("other.notes",) and not html.info(c)["layers"]


def test_no_implicit_scripts_refresh_or_render_on_inspection(canvas, calls):
    c = canvas
    first = put(c, scripts=True, paper=True)
    assert html.info(c)["revision"] == first["revision"] and html.source(c, "title") == TEXT
    assert not put(c, scripts=True, paper=True)["changed"] and len(calls) == 1
    assert c.version == first["revision"]
    with pytest.raises(ValueError, match="--scripts"):
        put(c, html.source(c, "title"))
    with pytest.raises(ValueError, match="--paper"):
        put(c, scripts=True)
    assert c.version == first["revision"] and len(calls) == 1
    put(c, html.source(c, "title"), scripts=False, paper=False)
    assert calls[-1] == (TEXT, 40, 30, {"scripts": False, "paper": False, "timeout_ms": 15000})
    assert put(c, refresh=True)["changed"] and len(calls) == 3


def test_preflight_on_new_and_unchanged_source_and_stale_base(canvas, calls):
    c = canvas
    base = c.version
    with pytest.raises(PreflightError) as error:
        put(c, "warning", strict=True)
    assert c.version == base and not html.info(c)["layers"]
    first = put(c, "warning")
    assert error.value.issues == first["issues"]
    with pytest.raises(PreflightError):
        put(c, "warning", strict=True)
    with pytest.raises(ConflictError):
        html.put(c, "title", EDIT, base=base)
    with pytest.raises(ConflictError):
        html.remove(c, "title", base=base, detach=True)
    assert len(calls) == 2 and c.version == first["revision"]


@pytest.mark.parametrize(
    "action", ["stroke", "constrain", "replace", "move", "rotate", "missing", "lock"]
)
def test_unexpected_native_edits_never_clobbered(canvas, calls, action):
    c = canvas
    layer = put(c, box=BOX)["layer"]
    mark = c.operations(layer)[0]["id"]
    if action == "stroke":
        c.stroke([(20, 20), (33, 22)], "red", 4, layer=layer)
    elif action == "constrain":
        c.constrain(mark, (3, 5, 7, 12))
        c.configure(layer, opacity=0)
    elif action == "replace":
        c.delete(mark)
        c.write(Image.new("RGBA", (16, 12), "red"), BOX[:2], layer=layer)
    elif action == "move":
        c.transform(mark, translate=(1, 1))
    elif action == "rotate":
        c.transform(mark, angle=180, origin=(11, 11))
    elif action == "missing":
        c.remove_layer(layer)
        c.layer(layer)  # A misleading native name must never resolve as the old ID.
    else:
        c.configure(layer, alpha_lock=True)
    base, before, pixels = c.version, c.layers(), c.image().tobytes()
    with pytest.raises(ConflictError):
        put(c, EDIT)
    with pytest.raises(ConflictError):
        html.remove(c, "title", base=base)
    assert c.version == base and len(calls) == 1
    assert html.remove(c, "title", base=base, detach=True)["detached"]
    assert not html.info(c)["layers"] and c.attachment_names() == ("other.notes",)
    assert c.layers() == before and c.image().tobytes() == pixels


def test_no_implicit_clipping_transfer_or_ignored_tag(canvas):
    c = canvas
    layer = put(c)["layer"]
    c.layer("ink", clip=True)
    with pytest.raises(ConflictError, match="clipping"):
        html.remove(c, "title", base=c.version)
    c.tag("keep", c.operations(layer)[0]["id"])
    base = c.version
    with pytest.raises(ConflictError):
        put(c, EDIT)
    assert c.version == base and html.source(c, "title") == TEXT


def test_existing_design_objects_and_html_can_be_edited_independently(tmp_path, calls):
    path = tmp_path / "mixed.photomind"
    template = {
        "boards": [{"id": "poster", "width": 100, "height": 50}],
        "nodes": [{"id": "bg", "type": "rect", "box": [0, 0, 100, 50], "fill": "#ffff00"}],
    }
    doc = Design.create(path, template)
    c = doc.canvas
    old = c.attachment("studio.design")
    layer = put(c, box=BOX, above="bg")["layer"]
    assert c.attachment("studio.design") == old
    c.save(path)
    doc = Design.open(path)
    doc.apply({"bg": {"fill": "#00ffff"}}, base=doc.version)
    c = Canvas.open(path)
    assert html.source(c, "title") == TEXT and put(c, EDIT)["layer"] == layer
    assert c.sample(60, 20) == (0, 255, 255, 255)
    assert c.sample(4, 6) == (0, 0, 255, 255)


@pytest.mark.parametrize(
    "options",
    [
        {"box": [0, 0, True, 3]},
        {"box": [0, 0, 41, 30]},
        {"box": [-1, 0, 10, 10]},
        {"box": [0, 0, 0, 5]},
        {"above": "missing"},
        {"scripts": 1},
        {"paper": True},
        {"timeout_ms": 0},
    ],
)
def test_bad_arguments_never_render(canvas, calls, options):
    base = canvas.version
    with pytest.raises(ValueError):
        put(canvas, **options)
    assert not calls and canvas.version == base


def test_source_limit_is_counted_in_utf8_bytes_before_render(canvas, calls, monkeypatch):
    monkeypatch.setattr(html, "MAX_SOURCE", 8)
    with pytest.raises(ValueError, match="exceeds"):
        put(canvas, "一二三")
    assert not calls


def test_attachment_failure_rolls_back_pixels_and_source(canvas, monkeypatch):
    c = canvas
    put(c)
    base, before = c.version, c.image().tobytes()
    with monkeypatch.context() as patch:
        patch.setattr(html, "_MAX_INDEX", len(c.attachment(html.INDEX)))
        with pytest.raises(ValueError, match="index exceeds"):
            put(c, "warning")
    assert c.version == base and html.source(c, "title") == TEXT
    assert c.image().tobytes() == before


@pytest.mark.parametrize("damage", ["future", "field", "duplicate", "source", "pixels"])
def test_altered_index_and_sources_fail_closed(canvas, calls, damage):
    c = canvas
    put(c)
    doc = json.loads(c.attachment(html.INDEX))
    row = doc["records"]["title"]
    if damage == "future":
        doc["schema"] = 2
    elif damage == "field":
        row["future"] = "unsupported"
    elif damage == "duplicate":
        doc["records"]["other"] = row
    elif damage == "source":
        slot = next(k for k in c.attachment_names() if k.startswith(html.INDEX + ".source-"))
        c.set_attachment(slot, b"do not overwrite")
    else:
        row["pixels"] = "0" * 64
    c.set_attachment(html.INDEX, json.dumps(doc).encode())
    base = c.version
    with pytest.raises((ValueError, ConflictError)):
        put(c, EDIT)
    assert c.version == base and len(calls) == 1
