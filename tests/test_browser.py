"""Real, headless browser captures when the optional HTML dependencies are present."""

from pathlib import Path

import pytest

from photomind_design.browser import render_html


def capture(source, width=160, height=100, **options):
    try:
        return render_html(source, width, height, **options)
    except ValueError as exc:
        if str(exc).startswith("Install the HTML renderer"):
            pytest.skip(str(exc))
        raise


@pytest.mark.parametrize(
    "options",
    [
        {"scripts": 1},
        {"scripts": "false"},
        {"paper": True},
        {"paper": "true", "scripts": True},
        {"timeout_ms": 0},
        {"timeout_ms": 120001},
    ],
)
def test_validate_before_launch(options):
    with pytest.raises(ValueError):
        render_html("<p>safe</p>", 100, 100, **options)


def test_source_and_size_budget():
    with pytest.raises(ValueError, match="nonempty"):
        render_html("", 100, 100)
    with pytest.raises(ValueError, match="16 MiB"):
        render_html("文" * 5_600_000, 100, 100)
    with pytest.raises(ValueError, match="viewport"):
        render_html("<p>large</p>", 4001, 4000)


def test_transparent_inline_svg_and_inert_scripts():
    image, issues = capture("""
        <!doctype html>
        <style>body { margin:0 } svg { display:block }</style>
        <body onload="document.body.style.background='blue'">
        <svg width="40" height="30"><rect width="40" height="30" fill="#ee6633"/></svg>
        <script>document.body.style.background='red'; throw Error('not run')</script>
    """)
    assert not issues
    assert image.size == (160, 100)
    assert image.mode == "RGBA"
    assert image.getpixel((2, 2)) == (238, 102, 51, 255)
    assert image.getpixel((100, 50))[3] == 0


def test_trusted_script_readiness_and_css_background():
    image, issues = capture(
        """
        <!doctype html><body style="background:red">
        <script>
        window.ready = false;
        setTimeout(() => {
            document.body.style.background = "#123456";
            window.ready = true;
        }, 100);
        </script>
        """,
        scripts=True,
    )
    assert not issues
    assert image.getpixel((159, 99)) == (18, 52, 86, 255)


def test_embedded_and_missing_assets():
    image, issues = capture("""
        <!doctype html><style>body {margin:0} img {display:block;width:16px;height:16px}</style>
        <img src="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg'
            width='16' height='16'%3E%3Crect width='16' height='16' fill='red'/%3E%3C/svg%3E">
        <img id="network" src="https://photomind.invalid/photo.png">
        <img id="local" src="file:///missing.png">
        <img id="broken" src="data:image/png;base64,AAAA">
        <div id="bg" style="background:url(missing.png);height:10px"></div>
    """)
    assert image.getpixel((8, 8)) == (255, 0, 0, 255)
    assert {item["id"] for item in issues if item["code"] == "missing-asset"} == {
        "network",
        "local",
        "broken",
        "bg",
    }


def test_text_overflow_overlap_and_hidden_decoration():
    _, issues = capture("""
        <!doctype html>
        <style>
            body {margin:0; font:16px/20px sans-serif}
            #title {width:30px; white-space:nowrap; overflow:hidden}
            #a, #b, #ornament {position:absolute; top:40px; left:10px}
            #ornament {width:80px; height:30px; background:rgba(0,0,0,.2)}
            #end {position:absolute; left:155px; top:72px; white-space:nowrap}
        </style>
        <div id="title">Long title</div>
        <div id="beside" style="position:absolute;left:40px;top:0">Beside</div>
        <div id="ornament"></div>
        <div id="a">Hello</div><div id="b">World</div>
        <div id="end">end</div>
        <div hidden id="hidden">Hidden words</div>
    """)
    assert {"code": "overflow", "id": "title"} in issues
    assert {"code": "viewport-overflow", "id": "end"} in issues
    assert {"code": "overlap", "id": "b", "other": "a"} in issues
    assert len(issues) == 3


def test_static_title_edit_keeps_english_outlines_identical():
    path = Path(__file__).resolve().parents[1] / "examples" / "ink" / "type.html"
    source = path.read_text(encoding="utf-8")
    before, _ = capture(source, 1200, 1600)
    after, _ = capture(source.replace("飞白</div>", "墨舞</div>"), 1200, 1600)
    lower = (0, 640, 1200, 1600)
    assert before.crop(lower).tobytes() == after.crop(lower).tobytes()


def test_trusted_script_failure():
    with pytest.raises(ValueError, match="HTML script error: .*oops"):
        capture("<script>throw Error('oops')</script>", scripts=True)


def test_paper_dot_grid_renders_two_colors():
    source = """
        <!doctype html>
        <style>body {margin:0} #dots {width:160px; height:100px}</style>
        <div id="dots"></div>
        <script>
        new Paper.ShaderMount(document.getElementById("dots"), Paper.dotGridFragmentShader, {
            u_originX: .5, u_originY: .5, u_scale: 1,
            u_colorBack: [0, 0, 1, 1], u_colorFill: [1, 0, 0, 1],
            u_dotSize: 5, u_gapX: 20, u_gapY: 20, u_shape: Paper.DotGridShapes.circle
        });
        </script>
    """
    try:
        image, issues = capture(source, scripts=True, paper=True)
    except ValueError as exc:
        if "Paper Shaders: WebGL is not supported" in str(exc):
            pytest.skip(str(exc))
        raise
    assert not issues
    assert image.getchannel("A").getextrema() == (255, 255)
    assert image.getchannel("R").getextrema() == (0, 255)
    assert image.getchannel("B").getextrema() == (0, 255)


def test_unready_document_times_out():
    with pytest.raises(ValueError, match="timeout"):
        capture("<script>window.ready = false</script>", scripts=True, timeout_ms=2500)
