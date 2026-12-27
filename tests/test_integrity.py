"""Cross-process handoffs and destructive edge cases using public PhotoMind APIs."""

import json
import os
import subprocess
import sys

import pytest
from impasto import Canvas, ConflictError
from PIL import Image

from photomind_design import Design

SOURCE = "studio.design"


@pytest.fixture()
def template():
    return {
        "boards": [{"id": "front", "width": 100, "height": 40}],
        "nodes": [
            {"id": "left", "type": "rect", "box": [2, 2, 40, 30], "fill": "#ff0000"},
            {"id": "right", "type": "rect", "box": [55, 2, 40, 30], "fill": "#00ff00"},
        ],
    }


@pytest.fixture()
def project(tmp_path, template):
    return Design.create(tmp_path / "poster.photomind", template)


def run_python(script, *files):
    # Also works with a source checkout or a wheel installed into a test prefix.
    runtime = json.dumps([os.path.abspath(item) for item in sys.path])
    subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", script, runtime, *files],
        check=True,
        timeout=45,
        cwd=files[0].parent,
        env={**os.environ, "IMPASTO_LIVE": "0"},
    )


def test_host_without_plugin_can_edit_and_save_a_copy(project, tmp_path):
    original = project.path.read_bytes()
    copy = tmp_path / "human.photomind"
    run_python(
        """
import sys, json
sys.path[:0] = json.loads(sys.argv[1])
for package in ("photomind_design", "skia", "uharfbuzz", "uniseg"):
    sys.modules[package] = None
from impasto import Canvas
doc = Canvas.open(sys.argv[2])
assert doc.image().getpixel((8, 8)) == (255, 0, 0, 255)
base = doc.version
with doc.edit("human", base=base):
    doc.layer("notes")
    doc.stroke([(3, 36), (45, 36)], "blue", 3)
    doc.set_attachment("other.notes", b"do not erase")
doc.undo()
assert doc.version == base and doc.attachment("other.notes") is None
doc.redo()
doc.save(sys.argv[3])
""",
        project.path,
        copy,
    )
    design = Design.open(copy)
    note = design.canvas.layer_id("notes")
    prior = design.canvas.image(layer=note).tobytes()
    assert design.canvas.attachment(SOURCE) == project.canvas.attachment(SOURCE)
    design.apply({"right": {"fill": "#0000ff"}}, base=design.version)
    opened = Canvas.open(copy)
    assert opened.attachment("other.notes") == b"do not erase"
    assert opened.image(layer=note).tobytes() == prior
    assert opened.image().getpixel((70, 8)) == (0, 0, 255, 255)
    assert project.path.read_bytes() == original
    assert any(issue["code"] == "native-stack" for issue in design.check(deep=True))
    with pytest.raises(ValueError):
        design.export(tmp_path / "missing-notes.pdf")
    assert not (tmp_path / "missing-notes.pdf").exists()


def test_wrong_base_and_competing_process_never_overwrite_a_newer_file(project):
    stale = project.version
    original = project.path.read_bytes()
    patch = {"right": {"fill": "#0000ff"}}
    with pytest.raises(ConflictError):
        project.apply(patch, base="wrong")
    assert project.path.read_bytes() == original
    run_python(
        """
import sys, json
sys.path[:0] = json.loads(sys.argv[1])
from photomind_design.project import Design
doc = Design.open(sys.argv[2])
doc.apply({"left": {"fill": "#ff00ff"}}, base=doc.version, label="second agent")
""",
        project.path,
    )
    winner = Design.info(project.path)["revision"]
    assert winner != stale
    after = project.path.read_bytes()
    with pytest.raises(ConflictError):
        project.apply(patch, base=stale)
    assert project.path.read_bytes() == after
    assert project.version == project.canvas.version == winner
    assert project.preview().getpixel((8, 8)) == (255, 0, 255, 255)
    assert project.preview().getpixel((70, 8)) == (0, 255, 0, 255)
    project.apply(patch, base=winner)
    result = Design.open(project.path)
    assert result.preview().getpixel((8, 8)) == (255, 0, 255, 255)
    assert result.preview().getpixel((70, 8)) == (0, 0, 255, 255)


@pytest.mark.parametrize("action", ["patch", "remove"])
def test_human_brushwork_blocks_only_edits_to_its_own_layer(project, tmp_path, action):
    human = Canvas.open(project.path)
    left = human.layer_id("left")
    human.stroke([(5, 8), (40, 22)], "blue", 4, layer=left)
    human.save()
    original = human.image(layer=left).tobytes()
    design = Design.open(project.path)
    design.apply({"right": {"fill": "#ffff00"}}, base=design.version)
    assert design.canvas.image(layer=left).tobytes() == original
    before = project.path.read_bytes()
    with pytest.raises(ConflictError):
        if action == "patch":
            design.apply({"left": {"fill": "#000000"}}, base=design.version)
        else:
            design.apply({}, remove=["left"], base=design.version)
    assert project.path.read_bytes() == before
    with pytest.raises(ValueError):
        design.export(tmp_path / "missing-stroke.svg")
    design.export(tmp_path / "proof.png")
    with Image.open(tmp_path / "proof.png") as proof:
        assert proof.tobytes() == Canvas.open(project.path).image().tobytes()


def test_native_edit_with_unchanged_mark_id_bounds_and_count(project):
    human = Canvas.open(project.path)
    [mark] = human.operations("left")
    human.constrain(mark["id"], (2, 2, 10, 30))
    assert human.operations("left") == [mark]
    human.save()
    design = Design.open(project.path)
    assert {"id": "left", "code": "native-edit"} in design.check(deep=True)
    with pytest.raises(ConflictError):
        design.apply({"left": {"fill": "#ff00ff"}}, base=design.version)
    assert Canvas.open(project.path).image().tobytes() == human.image().tobytes()


def test_failed_save_leaves_no_unsaved_half_transaction(project, monkeypatch):
    version, history = project.version, project.canvas.history()
    before = project.path.read_bytes()
    original = project.preview().tobytes()

    def fail(*args, **kwargs):
        raise OSError("disk unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(Canvas, "save", fail)
        with pytest.raises(OSError, match="disk unavailable"):
            project.apply({"left": {"fill": "#00ffff"}}, base=version, remove=["right"])
    assert project.version == project.canvas.version == version
    assert project.canvas.history() == history
    assert project.path.read_bytes() == before
    assert project.preview().tobytes() == original
    assert project.check(deep=True) == []
    project.apply({"left": {"fill": "#00ffff"}}, base=version)
    assert Design.open(project.path).preview().getpixel((8, 8)) == (0, 255, 255, 255)


def test_failed_png_does_not_publish_a_partial_file(project, tmp_path, monkeypatch):
    target = tmp_path / "delivery.png"

    def fail(image, stream, *args, **kwargs):
        stream.write(b"partial")
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(Image.Image, "save", fail)
        with pytest.raises(OSError, match="disk full"):
            project.export(target)
    assert not target.exists()
    project.export(target)
    with Image.open(target) as proof:
        assert proof.tobytes() == project.preview().tobytes()
    before = target.read_bytes()
    with pytest.raises((ValueError, FileExistsError)):
        project.export(target)
    assert target.read_bytes() == before


def test_native_undo_to_blank_does_not_mask_a_write_conflict(project):
    host = Canvas.open(project.path)
    host.undo()
    host.save()
    before = project.path.read_bytes()
    with pytest.raises(ConflictError):
        project.apply({"right": {"fill": "#123456"}}, base=project.version)
    assert project.path.read_bytes() == before
    assert Canvas.open(project.path).version == host.version


@pytest.mark.parametrize("move", ["undo", "redo"])
def test_unsupported_history_target_cannot_be_saved_as_current(project, move):
    host = Canvas.open(project.path)
    valid = host.attachment(SOURCE)
    host.set_attachment(SOURCE, b'{"schema":42}')
    if move == "undo":
        host.set_attachment(SOURCE, valid)
    else:
        host.undo()
    host.save()
    design = Design.open(project.path)
    before = project.path.read_bytes()
    with pytest.raises((ValueError, ConflictError)):
        getattr(design, move)(base=host.version)
    assert project.path.read_bytes() == before
    assert Design.open(project.path).version == host.version
    assert design.version == design.canvas.version == host.version


def test_vector_export_refuses_source_that_no_longer_matches_native_pixels(project, tmp_path):
    # This can happen after a bad migration or if rendering resolves a different font.
    host = Canvas.open(project.path)
    source = json.loads(host.attachment(SOURCE))
    source["template"]["nodes"][0]["fill"] = "#0000ff"
    host.set_attachment(SOURCE, json.dumps(source).encode())
    host.save()
    design = Design.open(project.path)
    assert design.preview().getpixel((8, 8)) == (255, 0, 0, 255)
    assert any(issue["id"] == "left" for issue in design.check(deep=True))
    for ext in ("svg", "pdf"):
        target = tmp_path / f"mismatch.{ext}"
        with pytest.raises((ValueError, ConflictError)):
            design.export(target)
        assert not target.exists()


@pytest.mark.parametrize("asset", ["../outside.png", "f" * 64])
def test_uninstantiated_component_cannot_publish_a_dangling_asset(tmp_path, template, asset):
    template["components"] = {"unused": {"type": "image", "asset": asset}}
    target = tmp_path / "bad.photomind"
    with pytest.raises(ValueError):
        Design.create(target, template)
    assert not target.exists()


def test_alias_cannot_shadow_an_immutable_asset_address(tmp_path, template):
    # A digest beginning with a letter would also satisfy a generic object ID rule.
    alias = "a" * 64
    photo = tmp_path / "photo.png"
    Image.new("RGB", (12, 10), "blue").save(photo)
    template["nodes"] = [
        {"id": "hero", "type": "image", "box": [0, 0, 48, 30], "asset": alias},
    ]
    with pytest.raises(ValueError):
        Design.create(tmp_path / "shadow.photomind", template, images={alias: photo})


def test_string_removal_never_iterates_over_unrelated_single_letter_ids(tmp_path, template):
    template["nodes"] = [
        {"id": key, "type": "rect", "box": [i * 20, 0, 18, 18]}
        for i, key in enumerate(["AB", "A", "B", "C"])
    ]
    doc = Design.create(tmp_path / "names.photomind", template)
    before = doc.path.read_bytes()
    with pytest.raises((ValueError, TypeError)):
        doc.apply({}, base=doc.version, remove="AB")
    assert doc.path.read_bytes() == before
    doc.apply({}, base=doc.version, remove=["AB"])
    assert [row["id"] for row in Design.open(doc.path).nodes()] == ["A", "B", "C"]
