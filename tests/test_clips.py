"""Clipping must follow the painted edge and the actual containing block."""

from test_browser import capture


def test_padding_edge_and_clip_margin_match_the_png():
    image, issues = capture(
        """
        <!doctype html>
        <style>
            body {margin:0; font:48px/60px Arial,sans-serif}
            section {height:150px}
            div {position:relative; width:86px; height:60px; overflow:hidden}
            span {position:absolute; left:70px; top:0}
            #border, #scroll, #scaled {border:16px solid transparent}
            #scroll {padding:5px; overflow:auto}
            #scroll span {left:80px}
            #paint {contain:paint; overflow:visible}
            #margin {overflow:clip; overflow-clip-margin:22px}
            #reference {overflow:visible}
            #fits {padding:10px}
            #scaled {transform:scale(1.5); transform-origin:0 0}
        </style>
        <section><div id="border"><span>H</span></div></section>
        <section><div id="scroll"><span>H</span></div></section>
        <section><div id="paint"><span>H</span></div></section>
        <section><div id="margin"><span>H</span></div></section>
        <section><div id="reference"><span>H</span></div></section>
        <section><div id="fits"><span>H</span></div></section>
        <section><div id="scaled"><span>H</span></div></section>
        """,
        width=200,
        height=1050,
    )
    assert len(issues) == 4
    assert all(row["code"] == "overflow" and row["direction"] == "right" for row in issues)
    loss = {row["id"]: float(row["px"]) for row in issues}
    assert set(loss) == {"border", "scroll", "paint", "scaled"}
    alpha = image.getchannel("A")
    rows = [alpha.crop((0, y, 200, y + 150)) for y in range(0, 1050, 150)]
    assert rows[3].tobytes() == rows[4].tobytes() == rows[5].tobytes()
    # Compare the reported excess to the real ink in the unclipped reference.
    excess = rows[4].getbbox()[2] - 86
    assert excess > 4
    for key in ("border", "scroll", "paint"):
        assert abs(loss[key] - excess) <= 1
    assert abs(loss["scaled"] - excess * 1.5) <= 2


def test_positioned_text_and_empty_nested_intersections():
    image, issues = capture(
        """
        <!doctype html>
        <style>
            body {margin:0; font:48px/60px Arial,sans-serif}
            section {position:relative; height:100px}
            div {width:86px; height:60px; overflow:hidden}
            span {position:absolute; left:110px; top:0}
            #edge {position:fixed; left:185px; top:100px}
            #held {transform:translateZ(0)}
            #held span {position:fixed}
            #inner {position:relative; top:70px; width:45px}
        </style>
        <section>
            <div id="static"><span id="outside">H</span></div><span id="peer">H</span>
        </section>
        <section><div id="loose"><span id="edge">H</span></div></section>
        <section><div id="held"><span>H</span></div></section>
        <section><div id="outer"><div id="inner"><span>H</span></div></div></section>
        """,
        width=200,
        height=450,
    )
    overlap = [row for row in issues if row["code"] == "overlap"]
    assert len(overlap) == 1 and {overlap[0]["id"], overlap[0]["other"]} == {"outside", "peer"}
    assert len(issues) == 4
    assert {(row["code"], row["id"], row["direction"]) for row in issues if row not in overlap} == {
        ("viewport-overflow", "edge", "right"),
        ("overflow", "held", "right"),
        ("overflow", "inner", "right"),
    }
    alpha = image.getchannel("A")
    assert alpha.crop((0, 0, 200, 100)).getbbox()
    assert alpha.crop((0, 100, 200, 200)).getbbox()
    assert not alpha.crop((0, 200, 200, 450)).getbbox()


def test_rectangular_clips_on_inline_text_and_ancestors():
    image, issues = capture(
        """
        <!doctype html><style>
            body {margin:0; font:bold 40px/44px Arial,sans-serif}
            section {position:relative; height:100px}
            div {position:absolute; width:160px; height:64px; overflow:hidden;
                 border:10px solid transparent; padding:0}
            span {position:absolute; top:10px; left:12px}
            #inset {clip-path:inset(0 0 0 53px)}
            #rect {clip:rect(auto,190px,88px,53px)}
            #text {clip-path:inset(0 0 0 30px)}
            #percent {clip-path:inset(0 25% 0 0)}
            #inline {position:static; clip-path:inset(0 0 0 30px)}
            #ignored {position:static; clip:rect(0,0,0,0)}
            #empty {clip:rect(0,0,0,0)}
        </style>
        <section><div><span>HALL</span></div></section>
        <section><div id="inset"><span>HALL</span></div></section>
        <section><div id="rect"><span>HALL</span></div></section>
        <section><div><span id="text">HALL</span></div></section>
        <section><div><span id="percent">HALL</span></div></section>
        <section><span id="inline">HALL</span></section>
        <section><span id="ignored">HALL</span></section>
        <section><span id="empty">HALL</span></section>
        """,
        width=220,
        height=800,
    )
    alpha = image.getchannel("A")
    rows = [alpha.crop((0, y, 220, y + 100)) for y in range(0, 800, 100)]
    assert rows[1].tobytes() == rows[2].tobytes() != rows[0].tobytes()
    assert rows[3].tobytes() != rows[0].tobytes() != rows[4].tobytes()
    assert rows[5].tobytes() != rows[6].tobytes() and not rows[7].getbbox()
    assert len(issues) == 5 and all(row["code"] == "overflow" for row in issues)
    assert {(row["id"], row["direction"]) for row in issues} == {
        ("inset", "left"),
        ("rect", "left"),
        ("text", "left"),
        ("percent", "right"),
        ("inline", "left"),
    }


def test_zero_alpha_mask_does_not_hide_reports_for_painted_gradients():
    image, issues = capture(
        """
        <!doctype html><style>
            body {margin:0; font:bold 40px/44px Arial,sans-serif}
            div {position:relative; width:160px; height:60px; overflow:hidden}
            span {position:absolute; left:-30px}
            #zero span {mask-image:linear-gradient(transparent,transparent)}
            #parent {mask-image:radial-gradient(circle, #fff0 0%, transparent 90%)}
            #mixed span {mask-image:linear-gradient(transparent, black, transparent)}
            #layers span {mask-image:linear-gradient(transparent,transparent),
                                    linear-gradient(black,black)}
        </style>
        <div id="zero"><span>HALL</span></div>
        <div id="parent"><span>HALL</span></div>
        <div id="mixed"><span>HALL</span></div>
        <div id="layers"><span>HALL</span></div>
        """,
        width=180,
        height=240,
    )
    alpha = image.getchannel("A")
    assert not alpha.crop((0, 0, 180, 120)).getbbox()
    assert all(alpha.crop((0, y, 180, y + 60)).getbbox() for y in (120, 180))
    assert [(row["id"], row["direction"]) for row in issues] == [
        ("mixed", "left"),
        ("layers", "left"),
    ]
