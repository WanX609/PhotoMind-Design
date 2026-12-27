"""Generated text must be checked at its actual position without rewriting the art."""

import pytest
from impasto import Canvas
from test_browser import capture

from photomind_design import html_layers
from photomind_design.common import PreflightError


def test_strict_rejects_border_crop_tight_lines_and_generated_text_without_mutation():
    canvas = Canvas(600, 300)
    canvas.stroke([(0, 20), (43, 66)], "#da4f22", 3)
    revision, before = canvas.version, canvas.read().tobytes()
    source = """<!doctype html><style>
        body {margin:0}
        div {font:bold 40px/60px Consolas,monospace; position:absolute;
             white-space:nowrap; width:180px; left:0}
        #crop {width:75px; overflow:hidden; border-right:40px solid transparent}
        #tight {line-height:14px; top:125px}
        #tag {top:200px; overflow:hidden; width:42px}
        #tag::before {content:attr(data-label)}
        </style>
        <div id="crop">MMMM</div>
        <div id="tight">SALE<br>SALE</div>
        <div id="tag" data-label="MMMM"></div>
    """
    with pytest.raises(PreflightError) as caught:
        try:
            html_layers.put(canvas, "title", source, base=revision, strict=True)
        except ValueError as exc:
            if str(exc).startswith("Install the HTML renderer"):
                pytest.skip(str(exc))
            raise
    issues = caught.value.issues
    assert len(issues) == 3
    assert {(r["code"], r["id"], r.get("direction")) for r in issues} == {
        ("overflow", "crop", "right"),
        ("overflow", "tag", "right"),
        ("overlap", "tight", None),
    }
    assert canvas.version == revision and canvas.read().tobytes() == before
    assert not canvas.attachment_names()


def test_generated_text_can_overlap_and_clip_inside_its_own_box():
    image, issues = capture(
        """
        <!doctype html><style>
            body {margin:0; font:bold 36px/46px Arial}
            #sale::before {position:absolute; left:4px; top:0; content:"SALE"}
            #price::after {content:"DISCOUNT"; position:absolute; top:90px;
                           width:52px; overflow:hidden; border:10px solid transparent}
            #fit::before {content:"SALE"; position:absolute; left:210px; top:0}
            #fit:after {content:"";position:absolute;inset:0}
        </style>
        <div id="main">SALE</div><div id="sale"></div>
        <div id="price"></div><div id="fit"></div>
        """,
        350,
        180,
    )
    assert image.crop((10, 100, 62, 146)).getchannel("A").getbbox()
    assert len(issues) == 2
    overlap = next(r for r in issues if r["code"] == "overlap")
    assert {overlap["id"], overlap["other"]} == {"sale", "main"}
    clip = next(r for r in issues if r["code"] == "overflow")
    assert clip["id"] == "price" and clip["direction"] == "right"
