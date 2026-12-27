"""Exercise the human patch path without creating windows or starting a Tcl interpreter."""

import importlib
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from photomind_design import editor

TITLE = {
    "id": "title",
    "board": "poster",
    "type": "text",
    "box": [30, 90, 500, 140],
    "text": "夏 夜\nSummer\n",
    "font": "msyh.ttc",
    "size": 60,
    "fill": "#F3EFE6",
    "pin": {"x": "left", "dx": 30},
}


def test_form_import_without_tk(monkeypatch):
    monkeypatch.setitem(sys.modules, "tkinter", None)
    importlib.reload(editor)
    with pytest.raises(RuntimeError, match="pm-design patch"):
        editor.run("never-opened.photomind")


def test_only_changed_fields_in_one_patch():
    doc = Mock()
    values = editor.fields(TITLE)
    assert values["text"] == "夏 夜\nSummer\n"
    assert editor.submit(doc, "v1", TITLE, values) is None
    doc.apply.assert_not_called()
    values.update(text="秋 夜\nAutumn\n", size="58", fill="#FF502E", y="103")
    result = editor.submit(doc, "v1", TITLE, values)
    assert result is doc.apply.return_value
    doc.apply.assert_called_once_with(
        {
            "title": {
                "text": "秋 夜\nAutumn\n",
                "size": 58,
                "fill": "#FF502E",
                "box": [30, 103, 500, 140],
            }
        },
        base="v1",
        images={},
        label="Edit title",
    )


def test_photo_replacement_allocates_a_new_key():
    node = {"id": "hero", "type": "image", "box": [0, 0, 100, 100], "asset": "shared"}
    photo = Path("new image.jpg")
    doc = Mock()
    editor.submit(doc, "v1", node, editor.fields(node), photo)
    args, kwargs = doc.apply.call_args
    new = args[0]["hero"]["asset"]
    assert new != node["asset"] and kwargs["images"] == {new: photo}


def test_pinned_position_uses_anchor_offsets_and_grid_without_detaching():
    from photomind_design.layout import resolve

    doc = Mock()
    node = {**TITLE, "pin": {"column": 1, "y": "top", "dy": 90}}
    template = {
        "boards": [{"id": "poster", "width": 600, "height": 900, "grid": {"columns": 3}}],
        "nodes": [node],
    }
    resolved = resolve(template)["title"]
    values = editor.fields(resolved)
    assert set(values).isdisjoint({"x", "y", "w"})
    assert values["column"] == values["span"] == "1" and values["dy"] == "90"
    values.update(column="2", span="2", dy="110")
    editor.submit(doc, "v1", resolved, values)
    patch = doc.apply.call_args.args[0]["title"]
    assert set(patch) == {"pin"}
    assert node["pin"] == resolved["pin"]
    node.update(patch)
    assert resolve(template)["title"]["box"] == [200, 110, 400, 140]


def test_reject_stale_revisions_without_retry_or_rebase():
    doc = Mock(version="v2")
    doc.apply.side_effect = RuntimeError("stale")
    values = {**editor.fields(TITLE), "text": "保留输入"}
    with pytest.raises(RuntimeError, match="stale"):
        editor.submit(doc, "v1", TITLE, values)
    assert doc.apply.call_count == 1 and doc.apply.call_args.kwargs["base"] == "v1"
    assert values["text"] == "保留输入"


def test_conflict_leaves_form_intact_and_discard_requires_consent():
    # Exercise the actual callbacks while substituting only the window and document.
    ui = object.__new__(editor.Editor)
    ui.design, ui.root, ui.dialog, ui.sync = Mock(), Mock(), Mock(), Mock()
    ui.design.apply.side_effect = RuntimeError("revision changed")
    ui.node, ui.photo, ui.base = TITLE, None, "original"
    ui.values = lambda: {**editor.fields(TITLE), "text": "草稿"}
    ui.save()
    ui.dialog.showerror.assert_called_once()
    ui.sync.assert_not_called()
    assert ui.base == "original" and ui.values()["text"] == "草稿"
    ui.dialog.askyesno.return_value = False
    ui.navigate("undo")
    ui.close()
    ui.design.undo.assert_not_called()
    ui.root.destroy.assert_not_called()
    ui.dialog.askyesno.return_value = True
    ui.navigate("redo")
    ui.design.redo.assert_called_once_with(base="original")
    ui.sync.assert_called_once()


def test_clicks_and_selection_outline_use_saved_board_coordinates():
    ui = object.__new__(editor.Editor)
    ui.node = TITLE
    ui.trial_nodes = None
    ui.nodes = [
        {**TITLE, "id": "paper", "box": [-30, 0, 650, 900]},
        TITLE,
        {**TITLE, "id": "headline", "board": "cover"},
    ]
    ui.design, ui.selector, ui.select, ui.canvas = Mock(), Mock(), Mock(), Mock()
    ui.design.board_size.return_value = (600, 900)
    ui.viewport = (20, 10, 0.5, 0.5)
    ui.highlight()
    assert ui.canvas.create_rectangle.call_args.args == (35, 55, 285, 125)
    ui.pick_object(Mock(x=35, y=55))
    ui.selector.current.assert_called_once_with(1)
    ui.select.assert_called_once()
    ui.pick_object(Mock(x=285, y=55))
    assert ui.selector.current.call_args.args == (0,)
    ui.pick_object(Mock(x=19, y=55))
    assert ui.select.call_count == 2
    ui.trial_nodes = [ui.nodes[0], {**TITLE, "box": [90, 110, 400, 100]}, ui.nodes[2]]
    ui.selector.current.return_value = 1
    ui.highlight()
    assert ui.canvas.create_rectangle.call_args.args == (65, 65, 265, 115)
    ui.pick_object(Mock(x=35, y=55))
    assert ui.selector.current.call_args.args == (0,)


def test_invalid_forms_cannot_write():
    doc = Mock()
    values = editor.fields(TITLE)
    for invalid in ({"x": "1.5"}, {"size": "0"}, {"h": "-5"}, {"type": "image"}):
        with pytest.raises(ValueError):
            editor.submit(doc, "v1", TITLE, {**values, **invalid})
    with pytest.raises(ValueError, match="locked"):
        editor.submit(doc, "v1", {**TITLE, "locked": True}, values)
    with pytest.raises(ValueError, match="image"):
        editor.submit(doc, "v1", TITLE, values, Path("photo.png"))
    doc.apply.assert_not_called()


def test_companion_data_pack_opens_in_headless_sdk():
    from impasto.tool_packs import read

    path = Path(__file__).resolve().parents[1] / "plugins" / "wanx609.design.pmpack"
    pack = read(path)
    assert set(pack) == {"manifest"}
    manifest = pack["manifest"]
    assert manifest["id"] == path.stem
    assert all(manifest[key] for key in ("canvases", "swatches", "commands"))


def test_form_and_agent_share_native_project_and_reject_a_stale_save(tmp_path):
    from impasto import ConflictError
    from PIL import Image

    from photomind_design.project import Design

    first, second = tmp_path / "a.png", tmp_path / "b.png"
    Image.new("RGB", (20, 20), "red").save(first)
    Image.new("RGB", (20, 20), "blue").save(second)
    path = tmp_path / "handoff.photomind"
    scene = {
        "boards": [{"id": "poster", "width": 60, "height": 30}],
        "nodes": [
            {"id": "hero", "type": "image", "box": [0, 0, 20, 20], "asset": "shared"},
            {"id": "copy", "type": "image", "box": [30, 0, 20, 20], "asset": "shared"},
        ],
    }
    agent = Design.create(path, scene, images={"shared": first})
    human = Design.open(path)
    original = human.version
    hero = human.nodes()[0]
    result = editor.submit(human, original, hero, editor.fields(hero), second)
    assert result["changed"] == ["hero"]
    with pytest.raises(ConflictError):
        agent.apply({"copy": {"box": [35, 0, 20, 20]}}, base=original)
    doc = Design.open(path)
    assert doc.version == result["revision"]
    proof = doc.preview()
    assert proof.getpixel((5, 5))[:3] == (0, 0, 255)
    assert proof.getpixel((35, 5))[:3] == (255, 0, 0)
    doc.undo(base=doc.version)
    assert Design.open(path).version == original
    doc.redo(base=original)
    assert Design.open(path).version == result["revision"]


def preview_form(path):
    from photomind_design.project import Design

    scene = {
        "boards": [{"id": "poster", "width": 80, "height": 40}],
        "nodes": [
            {"id": "hero", "type": "rect", "box": [5, 0, 20, 20], "fill": "#101113"},
            {
                "id": "label",
                "type": "rect",
                "box": [0, 0, 15, 15],
                "pin": {"to": "hero", "x": "after"},
            },
            {"id": "badge", "type": "ellipse", "box": [45, 0, 15, 15]},
        ],
    }
    ui = object.__new__(editor.Editor)
    ui.design = Design.create(path, scene)
    ui.base = ui.design.version
    ui.nodes = ui.design.nodes()
    ui.node = ui.nodes[0]
    ui.saved_findings = ui.design.check()
    ui.saved_proof = ui.proof = ui.design.preview()
    ui.trial_nodes = ui.content = ui.photo = None
    ui.values = lambda: {**editor.fields(ui.node), "w": "30"}
    for key in (
        "selector",
        "select",
        "preview_button",
        "revision",
        "issues",
        "summary",
        "canvas",
        "status",
        "error",
        "resize",
    ):
        setattr(ui, key, Mock())
    return ui


def test_preview_includes_reflow_and_issues_and_save_uses_original(tmp_path):
    from photomind_design.project import Design

    path = tmp_path / "draft.photomind"
    ui = preview_form(path)
    before = path.read_bytes()
    baseline = ui.base
    ui.toggle_preview()
    ui.error.assert_not_called()
    assert ui.trial_nodes[1]["box"] == [35, 0, 15, 15]
    assert ui.findings[0]["code"] == "overlap"
    assert ui.targets[-2:] == ["hero", "label"]
    expected = ui.proof.tobytes()
    assert expected != ui.saved_proof.tobytes()
    assert path.read_bytes() == before and ui.design.version == ui.base == baseline
    ui.toggle_preview()
    assert ui.proof is ui.saved_proof and ui.findings == [] and ui.trial_nodes is None
    assert ui.values()["w"] == "30"
    ui.toggle_preview()
    ui.edited()
    assert ui.proof is ui.saved_proof and ui.targets == [] and ui.trial_nodes is None
    assert path.read_bytes() == before
    ui.toggle_preview()
    ui.save()
    ui.error.assert_not_called()
    assert ui.base != baseline and ui.trial_nodes is None
    saved = Design.open(path)
    assert saved.preview().tobytes() == expected
    saved.undo(base=saved.version)
    assert saved.version == baseline


def test_form_preview_does_not_bypass_file_conflicts(tmp_path):
    from photomind_design.project import Design

    path = tmp_path / "conflict.photomind"
    ui = preview_form(path)
    ui.toggle_preview()
    assert ui.trial_nodes
    other = Design.open(path)
    other.apply({"hero": {"fill": "#FF502E"}}, base=other.version)
    latest = path.read_bytes()
    ui.save()
    ui.error.assert_called_once()
    assert ui.base != other.version
    assert ui.values()["w"] == "30"
    assert path.read_bytes() == latest
