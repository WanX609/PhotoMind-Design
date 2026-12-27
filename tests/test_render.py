"""Exercise the plugin renderer without a desktop or installed PhotoMind host."""

from io import BytesIO
from xml.etree.ElementTree import fromstring

import pytest
from PIL import Image, ImageChops, ImageStat

from photomind_design.render import default_font, font_hash, fonts, pdf, raster, svg
from photomind_design.typography import _font_stack, _lines, measure, outlines


def text(**fields):
    return {"type": "text", "box": [20, 40, 300, 80], "size": 36, "text": "Forest", **fields}


def font_with(chars, *candidates):
    available = {name.casefold(): name for name in fonts()}
    for name in candidates:
        if name.casefold() in available:
            name = available[name.casefold()]
            if not raster(text(font=name, fallback=[], text=chars))[1]:
                return name
    pytest.skip(f"Requires an installed font covering {chars}")


def test_font_index_confinement_and_fingerprint():
    name = default_font()
    assert name in fonts()
    digest = font_hash(name)
    assert len(digest) == 64 and font_hash(name.upper()) == digest
    assert raster(text(font=name, font_hash=digest))[1] == []
    with pytest.raises(ValueError, match="fingerprint"):
        raster(text(font=name, font_hash="0" * 64))
    for bad in ("../" + name, "C:/Windows/Fonts/" + name, "file:///tmp/font.ttf"):
        with pytest.raises(ValueError, match="unavailable"):
            raster(text(font=bad))


def test_mixed_runs_fallback_and_missing_glyph():
    latin = font_with("Forest", "arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf")
    han = font_with("城市", default_font(), "msyh.ttc", "NotoSansSC-VF.ttf")
    node = text(text="城市 Forest", font=latin, fallback=[han])
    image, issues = raster(node)
    assert not issues and image.getbbox()[:2] == (0, 0)
    assert raster({**node, "fallback": []})[1] == ["missing-glyph"]
    assert "missing-glyph" in raster(text(text="\U0010ffff"))[1]


def test_legal_breaks_do_not_split_graphemes_or_orphan_commas():
    han = font_with("城市", default_font(), "msyh.ttc", "NotoSansSC-VF.ttf")
    stack = tuple(_font_stack(text(font=han)))
    lines = list(_lines("春生夏长，秋收冬藏。", stack, 0, 90, True))
    assert len(lines) > 1 and "".join(lines) == "春生夏长，秋收冬藏。"
    assert not any(line[0] in "，。" for line in lines)
    assert list(_lines("e\u0301 a\r\n\r\nb", stack, 0, 1, True)) == ["e\u0301", "a", "", "b"]


def test_alignment_tracking_and_overflow_are_checked_before_clipping():
    left, issues = raster(text())
    assert not issues and left.mode == "RGBA" and left.size == (300, 80)
    assert left.getbbox()[:2] == (0, 0)
    center = raster(text(align="center"))[0].getbbox()
    assert abs(center[0] + center[2] - 300) <= 1
    assert raster(text(align="right"))[0].getbbox()[2] == 300
    assert raster(text(tracking=5))[0].getbbox()[2] > left.getbbox()[2] + 20
    assert raster(text(box=[0, 0, 50, 80], wrap=False))[1] == ["overflow"]
    assert raster(text(text="A\nB", line_height=90))[1] == ["overflow"]
    assert raster(text(text="A\nB", line_height=40))[1] == []


def test_variable_weight_changes_actual_outlines():
    name = font_with("城市", "NotoSansSC-VF.ttf")
    thin, thick = (raster(text(font=name, text="城市", weight=w))[0] for w in (100, 900))
    assert ImageStat.Stat(thick).sum[3] > ImageStat.Stat(thin).sum[3]


def test_measure_reports_drawn_bounds_fonts_and_shared_baselines():
    latin = font_with("ABC", "arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf")
    han = font_with("城市", default_font(), "msyh.ttc", "NotoSansSC-VF.ttf")
    node = text(
        text="ABC 城市\nABC",
        font=latin,
        fallback=[han],
        line_height=52,
        align="right",
        stroke="#123456",
        stroke_width=4,
        box=[10, 50, 300, 140],
    )
    result = measure(node)
    paths, warnings = outlines(node, 2)
    assert warnings == result["issues"] == []
    first, second = result["lines"]
    assert first["fonts"] == [latin, han] and second["fonts"] == [latin]
    assert second["baseline"] - first["baseline"] == pytest.approx(52)
    assert first["ink"][1] == pytest.approx(2, abs=0.001)
    for line, path in zip(result["lines"], paths, strict=True):
        assert line["ink"] == list(path.computeTightBounds())
        assert line["ink"][2] == pytest.approx(298, abs=0.001)
    with pytest.raises(ValueError, match="text object"):
        measure({"type": "rect"})


def test_fallback_above_cap_height_is_not_clipped_or_silently_respaced():
    latin = font_with("ABC", "arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf")
    han = font_with("城市", default_font(), "msyh.ttc", "NotoSansSC-VF.ttf")
    node = text(text="ABC\n城市", font=latin, fallback=[han], line_height=2)
    result = measure(node)
    a, b = result["lines"]
    assert b["baseline"] - a["baseline"] == pytest.approx(2)
    assert min(a["ink"][1], b["ink"][1]) == pytest.approx(0, abs=0.001)
    assert raster(node)[1] == result["issues"] == ["line-overlap"]
    assert not measure({**node, "line_height": 42})["issues"]


def test_emergency_wrap_preserves_graphemes_and_explicit_no_wrap():
    token = "e\u0301" * 15
    node = text(text=token, box=[0, 0, 86, 720])
    wrapped = measure(node)
    assert len(wrapped["lines"]) > 1 and not wrapped["issues"]
    assert "".join(line["text"] for line in wrapped["lines"]) == token
    assert all(not line["text"].startswith("\u0301") for line in wrapped["lines"])
    nowrap = measure({**node, "wrap": False})
    assert len(nowrap["lines"]) == 1 and nowrap["issues"] == ["overflow"]
    # An unbreakable cluster wider than its frame must remain visible to preflight.
    tiny = measure(text(text="e\u0301", box=[0, 0, 1, 80]))
    assert tiny["lines"][0]["text"] == "e\u0301" and tiny["issues"] == ["overflow"]


def test_last_single_ideograph_borrows_only_from_the_same_paragraph():
    han = font_with("城市出行", default_font(), "msyh.ttc", "NotoSansSC-VF.ttf")
    node = text(text="城市出行", box=[0, 0, 115, 140], font=han)
    assert [line["text"] for line in measure(node)["lines"]] == ["城市", "出行"]
    explicit = measure({**node, "text": "城市出\n行"})
    assert [line["text"] for line in explicit["lines"]] == ["城市出", "行"]


@pytest.mark.parametrize(
    "phrase, width, candidates",
    [
        ("AVAVAVAV", 45, ("arial.ttf", "LiberationSans-Regular.ttf", "DejaVuSans.ttf")),
        ("officeoffice", 62, ("times.ttf", "LiberationSerif-Regular.ttf", "DejaVuSerif.ttf")),
    ],
)
def test_emergency_break_remeasures_pair_kerning_and_overhang(phrase, width, candidates):
    latin = font_with("AV", *candidates)
    node = text(text=phrase, font=latin, box=[0, 0, width, 480])
    result = measure(node)
    assert result["issues"] == []
    assert "".join(row["text"] for row in result["lines"]) == node["text"]
    assert all(row["advance"] <= width and row["ink"][2] <= width for row in result["lines"])


def test_whitespace_soft_separators_and_blank_lines():
    node = text(text="   AB   \u2028C\tD\r\n\nE\u2029", box=[0, 0, 100, 360], size=20)
    result = measure(node)
    lines = result["lines"]
    assert not result["issues"]
    assert [line["text"] for line in lines] == ["AB", "C   D", "", "E", ""]
    assert lines[2]["ink"] is None and lines[2]["fonts"] == []
    assert lines[3]["baseline"] - lines[1]["baseline"] == pytest.approx(48)
    glued = measure(text(text="A\u00a0B", box=[0, 0, 30, 90]))
    assert len(glued["lines"]) == 1 and glued["issues"] == ["overflow"]


def test_tracking_applies_between_graphemes_and_skips_invisible_controls():
    def advance(s, tracking):
        return measure(text(text=s, tracking=tracking))["lines"][0]["advance"]

    cluster = "e\u0301"
    assert advance(cluster * 3, 4) - advance(cluster * 3, 0) == pytest.approx(8)
    assert advance("A\u200bB", 5) == pytest.approx(advance("AB", 5))
    assert advance("ABC", -2) - advance("ABC", 0) == pytest.approx(-4)
    absent = measure(text(text="A\U0010ffff\ufe0f"))
    assert absent["issues"] == ["missing-glyph"]
    assert absent["lines"][0]["missing"] == ["\U0010ffff\ufe0f"]


def test_measure_reports_effective_weight_at_variable_font_limits():
    name = font_with("城市", "NotoSansSC-VF.ttf")
    result = measure(text(font=name, text="城市", weight=1000))
    heavy = measure(text(font=name, text="城市", weight=900))
    assert result == heavy
    assert result["lines"][0]["weights"][name] == pytest.approx(900)


def photo():
    source = Image.new("RGB", (80, 40), "red")
    source.paste("blue", (40, 0, 80, 40))
    data = BytesIO()
    source.save(data, "PNG")
    return data.getvalue()


def test_image_focus_containment_stretch_and_transparency():
    node = {"type": "image", "box": [45, 50, 40, 40], "asset": "hero"}
    for focus, expected in ((0, (255, 0, 0, 255)), (1, (0, 0, 255, 255))):
        image, issues = raster({**node, "focus": [focus, 0.5]}, photo())
        assert not issues and image.getpixel((20, 20)) == expected
    assert raster({**node, "fit": "contain"}, photo())[0].getbbox() == (0, 10, 40, 30)
    assert raster({**node, "fit": "stretch"}, photo())[0].getbbox() == (0, 0, 40, 40)
    with pytest.raises(ValueError, match="asset"):
        raster(node)
    with pytest.raises(ValueError, match="asset"):
        raster(node, b"not an image")


def test_translucent_assets_keep_straight_alpha_at_layer_boundary():
    data = BytesIO()
    Image.new("RGBA", (4, 4), (255, 0, 0, 90)).save(data, "PNG")
    image, issues = raster({"type": "image", "box": [0, 0, 40, 40]}, data.getvalue())
    assert not issues and image.getpixel((10, 20)) == (255, 0, 0, 90)


def test_vector_commands_and_inset_stroke():
    node = {
        "type": "rect",
        "box": [50, 0, 80, 40],
        "fill": "none",
        "stroke": "#5B239A",
        "stroke_width": 4,
        "radius": 6,
    }
    for kind in ("rect", "ellipse"):
        image, issues = raster({**node, "type": kind})
        assert not issues and image.getbbox() == (0, 0, 80, 40)
        assert image.getpixel((40, 1)) == (91, 35, 154, 255)
        assert image.getpixel((40, 20))[3] == 0
    commands = [
        ["M", 0, 0],
        ["Q", 10, 4, 25, 0],
        ["C", 30, 10, 50, 8, 80, 0],
        ["L", 80, 40],
        ["L", 0, 40],
        ["Z"],
    ]
    path = {"type": "path", "box": [0, 0, 80, 40], "commands": commands}
    assert raster(path)[0].getpixel((40, 20)) == (0, 0, 0, 255)


def test_svg_outlines_text_and_embeds_images_without_external_paths():
    nodes = [text(), {"type": "image", "box": [40, 110, 40, 40], "asset": "hero"}]
    data = svg(nodes, (400, 200), {"hero": photo()}.__getitem__)
    root = fromstring(data)
    assert root.attrib["viewBox"] == "0 0 400 200"
    assert root.findall(".//{*}path") and not root.findall(".//{*}text")
    assert b"data:image/png;base64," in data and b"file:" not in data


def test_pdf_physical_pages_and_vector_text():
    content = pdf([([text()], (600, 300)), ([text()], (1200, 600))], 300, None)
    assert content.startswith(b"%PDF-")
    reader = pytest.importorskip("pypdf").PdfReader(BytesIO(content))
    assert [(p.mediabox.width, p.mediabox.height) for p in reader.pages] == [(144, 72), (288, 144)]
    assert not list(reader.pages[0].images)


def test_independent_pdf_render_matches_local_layer_position():
    pdfium = pytest.importorskip("pypdfium2")
    node = text(fill="#643783")
    size = (350, 150)
    data = pdf([([node], size)], 72, None)
    with pdfium.PdfDocument(data) as document:
        page = document[0]
        bitmap = page.render(scale=1)
        result = bitmap.to_pil().convert("RGB")
    expected = Image.new("RGB", size, "white")
    layer, _ = raster(node)
    expected.paste(layer, (20, 40), layer)
    assert max(ImageStat.Stat(ImageChops.difference(result, expected)).mean) < 1
