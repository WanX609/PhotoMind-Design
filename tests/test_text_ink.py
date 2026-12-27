"""Real Chromium checks for text collisions and clipping, batched by layout."""

from PIL import ImageChops
from test_browser import capture


def test_multiline_collisions_and_shallow_intersections():
    image, issues = capture(
        """
        <!doctype html>
        <style>
            body {margin:0; font:bold 60px/22px Arial,sans-serif}
            div {position:absolute; top:40px; width:155px}
            .single {top:160px; line-height:60px}
        </style>
        <div id="br" style="left:20px">HHH<br>HHH</div>
        <div id="wrap" style="left:220px">HHH HHH</div>
        <div id="pre" style="left:420px;white-space:pre">HHH&#10;HHH</div>
        <div class="single" id="top" style="left:20px">HHH</div>
        <div class="single" id="bottom" style="left:20px;top:196px">HHH</div>
        <div class="single" id="normal" style="left:220px">HHH HHH</div>
        <div class="single" id="reference" style="left:420px">HHH</div>
        """,
        600,
        300,
    )
    # The same Hs at a 36px pitch share ink even though only a small fraction
    # of each line's height intersects. Verify this against a single clean row.
    mask = image.getchannel("A").crop((400, 160, 600, 220))
    shared = ImageChops.darker(mask.crop((0, 0, 200, 24)), mask.crop((0, 36, 200, 60)))
    assert shared.getextrema()[1] >= 128
    assert all(row["code"] == "overlap" for row in issues)
    assert {tuple(sorted((row["id"], row["other"]))) for row in issues} == {
        ("br", "br"),
        ("wrap", "wrap"),
        ("pre", "pre"),
        ("bottom", "top"),
    }


def test_inline_collisions_follow_ink_across_markup_and_style_changes():
    image, issues = capture(
        """
        <!doctype html>
        <style>
            body {margin:0; font:60px/76px Arial,sans-serif}
            div {position:absolute; left:30px; top:20px}
            .pull {margin-left:-43px}
        </style>
        <div id="title">AA<b id="bold" class="pull">AA</b></div>
        <div id="moved" style="top:120px">AA<b id="tag"
            style="position:relative;left:-43px">AA</b></div>
        <div style="top:220px"><span id="first">AA</span><b id="last" class="pull">AA</b></div>
        <div id="mixed" style="top:320px">文A<b id="em"
            style="margin-left:-35px;font-style:italic">A文</b></div>
        <div style="left:330px"><span><i>T</i></span><b>o</b></div>
        <div style="left:330px;top:120px"><span><i>V</i></span><b>A</b></div>
        <div style="left:330px;top:220px">HH<b>HH</b></div>
        """,
        600,
        430,
    )
    # A negative margin, relative positioning and a sibling wrapper all paint
    # the same two runs. Ordinary italic overhangs in the right column are clear.
    alpha = image.getchannel("A")
    assert len({alpha.crop((0, y, 300, y + 100)).tobytes() for y in (10, 110, 210)}) == 1
    assert all(row["code"] == "overlap" for row in issues)
    assert {tuple(sorted((row["id"], row["other"]))) for row in issues} == {
        ("bold", "title"),
        ("moved", "tag"),
        ("first", "last"),
        ("em", "mixed"),
    }


def test_wrapped_ink_fits_the_clip_like_explicit_line_breaks():
    image, issues = capture(
        """
        <!doctype html>
        <style>
            body {margin:0; font:bold 60px/52px Arial,sans-serif}
            div {position:absolute; top:32px; width:155px; height:104px; overflow:hidden}
        </style>
        <div id="wrap" style="left:20px">HHH HHH</div>
        <div id="br" style="left:220px">HHH<br>HHH</div>
        <div id="uncut" style="left:420px;overflow:visible">HHH HHH</div>
        <div id="cut" style="left:620px;height:80px">HHH HHH</div>
        """,
        800,
        170,
    )
    masks = [image.getchannel("A").crop((x, 0, x + 200, 170)) for x in (0, 200, 400, 600)]
    assert masks[0].tobytes() == masks[1].tobytes() == masks[2].tobytes()
    assert masks[3].tobytes() != masks[2].tobytes()
    assert [(row["code"], row["id"], row["direction"]) for row in issues] == [
        ("overflow", "cut", "bottom")
    ]


def test_negative_tracking_uses_ink_even_with_kerning_and_zero_advance():
    image, issues = capture(
        """
        <!doctype html><style>
            body {margin:0; font:700 88px/102px Arial,sans-serif}
            section {margin-left:25px; letter-spacing:-36px; white-space:nowrap}
            #small {font-size:38px}
            #normal {letter-spacing:0}
        </style>
        <section id="single">
            EE
        </section>
        <section><span id="a">A</span><span id="v">V</span></section>
        <section><span id="big">E</span><span id="small">E</span></section>
        <section id="normal">AVEE</section>
        """,
        400,
        420,
    )
    assert image.crop((25, 204, 160, 306)).getchannel("A").getbbox()
    assert all(row["code"] == "overlap" for row in issues)
    assert {tuple(sorted((r["id"], r["other"]))) for r in issues} == {
        ("single", "single"),
        ("a", "v"),
        ("big", "small"),
    }
