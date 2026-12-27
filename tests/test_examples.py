"""Render the actual offline Paper examples with WebGL2."""

from pathlib import Path

import pytest

from photomind_design.browser import render_html


def capture(name):
    source = (Path(__file__).resolve().parents[1] / "examples" / name).read_text(encoding="utf-8")
    try:
        image, issues = render_html(source, 300, 200, scripts=True, paper=True)
    except ValueError as exc:
        if str(exc).startswith("Install the HTML renderer") or "WebGL is not supported" in str(exc):
            pytest.skip(str(exc))
        raise
    assert not issues
    return image


def test_dusk_has_an_opaque_gradient():
    image = capture("dusk.html")
    assert image.getchannel("A").getextrema() == (255, 255)
    dark, light = image.getchannel("R").getextrema()
    assert light - dark > 150


def test_waves_leave_transparent_gaps():
    alpha = capture("waves.html").getchannel("A")
    low, high = alpha.getextrema()
    assert low == 0 and 150 < high < 255
    # The stroke curves across a row and repeats down a column.
    row_min, row_max = alpha.crop((0, 100, 300, 101)).getextrema()
    assert row_min == 0 and row_max > 150
    assert sum(alpha.getpixel((150, y)) > 100 for y in range(200)) > 10
