"""Visible ink and embedded assets in real Chromium captures."""

from test_browser import capture


def test_fully_hidden_poster_variants_do_not_collide():
    image, issues = capture("""
        <!doctype html><style>
            body {margin:0; font:bold 22px/32px Arial}
            div {position:absolute; left:4px; top:0}
            #tag::before {content:"SALE"; color:transparent}
        </style>
        <div id="title">EXHIBITION</div>
        <div id="clear" style="color:transparent">SALE</div>
        <div id="fill" style="-webkit-text-fill-color:transparent">SALE</div>
        <div id="filter" style="filter:opacity(0)"><span>SALE</span></div>
        <div id="crop" style="clip-path:inset(50%)"><span>SALE</span></div>
        <div id="tag"></div>
        <div style="clip-path:inset(0 100% 0 0)"><svg width="300" height="20"></svg></div>
        <div style="top:40px">EXHIBITION</div>
    """)
    assert not issues
    assert image.crop((0, 0, 160, 32)).tobytes() == image.crop((0, 40, 160, 72)).tobytes()


def test_transparent_fill_can_still_paint_visible_text():
    image, issues = capture(
        """
        <!doctype html><style>
            body {margin:0; font:bold 26px/40px Arial; color:transparent}
            div {margin-left:100px; white-space:nowrap}
            #gradient {background:linear-gradient(red, blue); background-clip:text}
            #stroke {-webkit-text-stroke:2px red}
            #shadow {text-shadow:1px 1px red}
            #fill {-webkit-text-fill-color:red}
        </style>
        <div id="gradient"><span id="inner">SALE</span></div>
        <div id="stroke">SALE</div>
        <div id="shadow">SALE</div>
        <div id="fill">SALE</div>
        """,
        width=128,
        height=160,
    )
    for y in range(0, 160, 40):
        assert image.crop((100, y, 128, y + 40)).getchannel("A").getbbox()
    assert {r["id"] for r in issues if r["code"] == "viewport-overflow"} == {
        "inner",
        "stroke",
        "shadow",
        "fill",
    }


def test_decode_embedded_css_and_svg_images_and_check_generated_assets():
    valid = (
        "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' "
        "height='12'%3E%3Crect width='12' height='12' fill='red'/%3E%3C/svg%3E"
    )
    invalid = "data:image/png;base64,AAAA"
    image, issues = capture(f"""
        <!doctype html><style>
            body {{margin:0}}
            div {{width:12px; height:12px}}
            #ok {{background:url("{valid}")}}
            #bad {{background-image:linear-gradient(red, blue),url("{invalid}")}}
            #tag::before {{content:""; display:block; background:url("{invalid}")}}
            #badge::after {{content:url(missing.png)}}
            #unused::before {{background:url(unused.png)}}
            #variant::before {{display:none; content:url("{invalid}")}}
            #inactive {{display:none; background:url(missing.png)}}
        </style>
        <div id="ok"></div><div id="bad"></div><div id="tag"></div>
        <div id="badge"></div><div id="unused"></div>
        <div id="variant"></div><div id="inactive"><img src="missing.png"></div>
        <svg style="display:none"><image href="{invalid}"/></svg>
        <svg width="30" height="16">
            <image id="valid" width="12" height="12" href="{valid}"/>
            <image id="broken" x="15" width="12" height="12" href="{invalid}"/>
        </svg>
    """)
    assert image.getpixel((5, 5)) == (255, 0, 0, 255)
    assert {r["id"] for r in issues if r["code"] == "missing-asset"} == {
        "bad",
        "tag",
        "badge",
        "broken",
    }
