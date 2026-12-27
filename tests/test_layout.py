"""Exercise public editing operations against real, reopenable PhotoMind projects."""

from xml.etree.ElementTree import fromstring

import pytest
from impasto import Canvas
from PIL import Image

from photomind_design import render
from photomind_design.layout import intersections, resolve
from photomind_design.project import Design


@pytest.fixture(autouse=True)
def offline_batch(monkeypatch):
    monkeypatch.setenv("IMPASTO_LIVE", "0")


def scene(*nodes, components=None):
    return {
        "ppi": 144,
        "boards": [
            {
                "id": "paper",
                "width": 240,
                "height": 160,
                "grid": {"columns": 4, "margin": 12, "gutter": 8},
            },
            {"id": "mobile", "width": 144, "height": 100},
        ],
        "components": components or {},
        "nodes": list(nodes),
    }


def rect(key, x=0, y=0, **fields):
    return {"id": key, "type": "rect", "box": [x, y, 20, 20], **fields}


def rows(doc):
    return {row["id"]: row for row in doc.nodes()}


def marks(doc):
    return {
        layer["name"]: (layer["id"], doc.canvas.operations(layer["id"])[0]["id"])
        for layer in doc.canvas.layers()
    }


def test_instance_override_master_propagation_and_reset(tmp_path):
    path = tmp_path / "components.photomind"
    source = scene(
        {"id": "printBadge", "component": "badge"},
        {"id": "phoneBadge", "component": "badge", "board": "mobile"},
        components={"badge": {"type": "rect", "box": [8, 9, 36, 20], "fill": "#FF0000"}},
    )
    doc = Design.create(path, source)
    initial = marks(doc)
    result = doc.apply({"phoneBadge": {"fill": "#00FF00"}}, base=doc.version)
    assert result["changed"] == ["phoneBadge"]
    assert marks(doc)["printBadge"] == initial["printBadge"]
    doc = Design.open(path)
    phone = marks(doc)["phoneBadge"]
    result = doc.apply({}, base=doc.version, components={"badge": {"fill": "#0000FF"}})
    assert result["changed"] == ["printBadge"]
    assert marks(doc)["phoneBadge"] == phone
    assert doc.preview("paper").getpixel((10, 10)) == (0, 0, 255, 255)
    assert doc.preview("mobile").getpixel((10, 10)) == (0, 255, 0, 255)
    doc.apply({"phoneBadge": {"fill": None}}, base=doc.version)
    doc = Design.open(path)
    assert "fill" not in doc.template()["nodes"][1]
    assert rows(doc)["phoneBadge"]["fill"] == "#0000FF"
    assert source["components"]["badge"]["fill"] == "#FF0000"
    assert doc.check(deep=True) == []


def test_grid_forward_reference_and_transitive_relayout(tmp_path, monkeypatch):
    source = scene(
        rect("price", pin={"to": "date", "x": "after", "dx": 2, "y": "top"}),
        rect("date", pin={"to": "title", "x": "left", "y": "after", "dy": 6}),
        rect("title", 0, 8, pin={"column": 2, "span": 2}),
        rect("unrelated", board="mobile"),
    )
    doc = Design.create(tmp_path / "grid.photomind", source)
    assert rows(doc)["title"]["box"] == [68, 8, 104, 20]
    assert rows(doc)["date"]["box"] == [68, 34, 20, 20]
    assert rows(doc)["price"]["box"] == [90, 34, 20, 20]
    assert source["nodes"][2]["box"] == [0, 8, 20, 20]
    before, calls = marks(doc), []
    draw = render.raster

    def observe(node, *args, **kwargs):
        calls.append(node["id"])
        return draw(node, *args, **kwargs)

    monkeypatch.setattr(render, "raster", observe)
    patch = {"title": {"pin": {"column": 3}, "box": [0, 8, 20, 30]}}
    result = doc.apply(patch, base=doc.version, strict=True)
    assert set(result["changed"]) == {"title", "date", "price"}
    assert sorted(calls) == ["date", "price", "title"]
    assert marks(doc)["unrelated"] == before["unrelated"]
    assert rows(doc)["title"]["box"] == [124, 8, 48, 30]
    assert rows(doc)["price"]["box"] == [146, 44, 20, 20]
    assert doc.preview("paper").getpixel((90, 35))[3] == 0
    assert doc.preview("paper").getpixel((146, 44))[3] == 255
    assert Design.open(doc.path).check(deep=True) == []


@pytest.mark.parametrize(
    "nodes",
    [
        [rect("a", pin={"to": "b", "x": "left"}), rect("b", pin={"to": "a", "y": "after"})],
        [rect("a", pin={"to": "b", "x": "left"}), rect("b", board="mobile")],
        [rect("a", pin={"to": "absent", "y": "after"})],
        [rect("a", pin={"x": "right", "dx": 1})],
        [rect("a", 221, 140)],
        [rect("a", pin={"column": 4, "span": 2})],
        [rect("a", pin={"column": 2, "x": "center"})],
        [rect("a"), rect("a", board="mobile")],
    ],
)
def test_invalid_geometry_is_rejected_before_rendering(nodes):
    with pytest.raises(ValueError):
        resolve(scene(*nodes))


def test_sweep_distinguishes_touching_overlays_and_different_boards():
    design = scene(
        rect("background", allow="*"),
        rect("title", allow=["underline"]),
        rect("underline", box=[2, 2, 8, 8]),
        rect("beside", 20, 0),
        rect("below", 0, 20),
        rect("other", board="mobile"),
        rect("collision", box=[15, 15, 3, 3]),
    )
    issues = list(intersections(resolve(design).values()))
    assert len(issues) == 1 and issues[0]["code"] == "overlap"
    assert {issues[0]["id"], issues[0]["other"]} == {"title", "collision"}


def test_non_strict_text_and_collision_diagnostics_survive_reopen(tmp_path):
    source = scene(
        {
            "id": "title",
            "type": "text",
            "text": "Label\U0010ffff",
            "size": 22,
            "wrap": False,
            "box": [0, 0, 15, 30],
        },
        rect("qr", 10, 10),
    )
    path = tmp_path / "proof.photomind"
    Design.create(path, source)
    report = Design.open(path).check(deep=True)
    assert {item["code"] for item in report} == {"missing-glyph", "overflow", "overlap"}
    (item,) = Design.info(path, only="title")["objects"]
    assert set(item["issues"]) == {"missing-glyph", "overflow"}


@pytest.mark.parametrize(
    "patch",
    [
        {"title": {"text": "X" * 120}},
        {"title": {"text": "\U0010ffff"}},
        {"qr": {"box": [90, 0, 20, 20]}},
    ],
)
def test_strict_rejection_rolls_back_pixels_attachments_and_history(tmp_path, patch):
    source = scene(
        {"id": "title", "type": "text", "text": "OK", "size": 18, "box": [0, 0, 100, 36]},
        rect("qr", 140, 0),
    )
    doc = Design.create(tmp_path / "rollback.photomind", source)
    photo = tmp_path / "photo.png"
    Image.new("RGB", (16, 16), "blue").save(photo)
    extra = {"id": "photo", "type": "image", "box": [0, 80, 20, 20], "asset": "imported"}
    version, before = doc.version, doc.path.read_bytes()
    history, names = doc.canvas.history(), doc.canvas.attachment_names()
    pixels, original = doc.preview("paper").tobytes(), marks(doc)
    with pytest.raises(ValueError, match="preflight"):
        doc.apply(patch, base=version, add=[extra], images={"imported": photo}, strict=True)
    assert doc.version == doc.canvas.version == version
    assert doc.path.read_bytes() == before and doc.canvas.history() == history
    assert doc.canvas.attachment_names() == names and marks(doc) == original
    assert doc.preview("paper").tobytes() == pixels
    assert doc.check(deep=True) == Design.open(doc.path).check(deep=True) == []
    doc.apply({"title": {"text": "Next"}}, base=version, strict=True)
    assert Design.info(doc.path, only="title")["objects"][0]["text"] == "Next"


def test_add_and_remove_share_a_single_undo_step(tmp_path):
    doc = Design.create(tmp_path / "layers.photomind", scene(rect("first"), rect("second", 50)))
    original, version = marks(doc), doc.version
    result = doc.apply({}, base=version, add=[rect("third", 75)], remove=["second"])
    assert set(result["changed"]) == {"second", "third"}
    current = marks(doc)
    assert set(current) == {"first", "third"} and current["first"] == original["first"]
    doc = Design.open(doc.path)
    doc.undo(base=doc.version)
    assert doc.version == version and marks(doc) == original
    doc.redo(base=doc.version)
    assert marks(doc) == current and doc.check(deep=True) == []


def test_replacing_one_shared_photo_is_local_and_self_contained(tmp_path):
    source = scene(
        {"id": "main", "component": "photo"},
        {"id": "copy", "component": "photo", "board": "mobile"},
        components={"photo": {"type": "image", "asset": "original", "box": [0, 0, 40, 40]}},
    )
    image_path = tmp_path / "source.png"
    Image.new("RGB", (48, 36), "red").save(image_path)
    doc = Design.create(tmp_path / "photos.photomind", source, images={"original": image_path})
    before = marks(doc)
    assert rows(doc)["main"]["asset"] == rows(doc)["copy"]["asset"]
    Image.new("RGB", (36, 48), "blue").save(image_path)
    result = doc.apply({"main": {"asset": "new"}}, base=doc.version, images={"new": image_path})
    assert result["changed"] == ["main"]
    doc = Design.open(doc.path)
    assert marks(doc)["copy"] == before["copy"]
    assert rows(doc)["main"]["asset"] != rows(doc)["copy"]["asset"]
    assert doc.preview(object_id="main").getpixel((20, 20)) == (0, 0, 255, 255)
    assert doc.preview(object_id="copy").getpixel((20, 20)) == (255, 0, 0, 255)
    doc.apply({"main": {"asset": None}}, base=doc.version)
    assert rows(doc)["main"]["asset"] == rows(doc)["copy"]["asset"]
    assert doc.preview(object_id="main").getpixel((20, 20)) == (255, 0, 0, 255)
    assert doc.check(deep=True) == []


def test_board_local_preview_export_and_whole_sheet_psd(tmp_path):
    source = scene(
        rect("red", box=[0, 0, 240, 160], fill="#FF0000"),
        rect("blue", box=[0, 0, 144, 100], fill="#0000FF", board="mobile"),
    )
    doc = Design.create(tmp_path / "boards.photomind", source)
    assert doc.canvas.size == (384, 160)
    assert doc.preview("paper", max_side=60).size == (60, 40)
    assert doc.preview("mobile", max_side=None).size == (144, 100)
    for ext in ("png", "svg"):
        with pytest.raises(ValueError, match="board"):
            doc.export(tmp_path / f"ambiguous.{ext}")
        assert not (tmp_path / f"ambiguous.{ext}").exists()
    with pytest.raises(ValueError, match="sheet"):
        doc.export(tmp_path / "one.psd", board="mobile")
    for board, size, pixel in (
        ("paper", (240, 160), (255, 0, 0, 255)),
        ("mobile", (144, 100), (0, 0, 255, 255)),
    ):
        png, svg = tmp_path / f"{board}.png", tmp_path / f"{board}.svg"
        doc.export(png, board=board)
        doc.export(svg, board=board)
        with Image.open(png) as image:
            assert image.size == size and image.getpixel((1, 1)) == pixel
        root = fromstring(svg.read_bytes())
        assert root.attrib["viewBox"] == f"0 0 {size[0]} {size[1]}"
    doc.export(tmp_path / "full.psd")
    sheet = Canvas.from_layered(tmp_path / "full.psd")
    assert sheet.size == doc.canvas.size
    assert [layer["name"] for layer in sheet.layers()] == ["red", "blue"]
    assert sheet.image().tobytes() == doc.canvas.image().tobytes()


def test_pdf_all_boards_and_single_selected_board(tmp_path):
    reader = pytest.importorskip("pypdf").PdfReader
    source = scene(rect("print"), rect("social", board="mobile"))
    doc = Design.create(tmp_path / "pages.photomind", source)
    for board, expected in ((None, [(120, 80), (72, 50)]), ("mobile", [(72, 50)])):
        output = tmp_path / f"pages-{board}.pdf"
        doc.export(output, board=board)
        pages = reader(output).pages
        assert [(p.mediabox.width, p.mediabox.height) for p in pages] == expected
