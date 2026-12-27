"""Build and audit Flight of Ink, a fictional exhibition, in a fresh output directory."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from impasto import Canvas, geometry
from PIL import Image

from photomind_design import html_layers

SOURCES = Path(__file__).resolve().parents[1] / "examples" / "ink"
BLACK, SMOKE, WHITE = "#151614", "#665f55", "#fff9e9"


def sweep(c, curve, widths, color=BLACK, brush="filbert", **options):
    """Specify the diameter in pixels at the start, middle and end of a gesture."""
    xy = geometry.path(curve, steps=48)
    scale = max(widths)
    pressure = np.interp(np.linspace(0, len(widths) - 1, len(xy)), range(len(widths)), widths)
    return c.stroke(
        xy,
        color,
        scale,
        pressure=pressure / scale,
        brush=brush,
        pressure_size=1,
        seed=len(xy) + int(scale),
        **options,
    )


def crane(c):
    # Two trailing legs and splayed toes. A broad dry sweep breaks into primary feathers.
    sweep(c, "M508 787 Q303 889 102 1034 L20 1095", [21, 10, 7, 9, 0], brush="round")
    sweep(c, "M490 814 Q279 957 143 1032 L56 1084", [19, 9, 6, 7, 0], brush="round")
    sweep(c, "M129 1015 Q69 1059 11 1069", [6, 4, 0])
    sweep(c, "M157 1024 Q99 1047 48 1054", [7, 4, 0])
    sweep(c, "M601 746 C341 401 290 601 -52 395", [48, 223, 173, 140, 1], SMOKE, "dry")
    for i, (x, y) in enumerate(
        [
            (11, 373),
            (-57, 396),
            (-24, 481),
            (18, 552),
            (-30, 617),
            (64, 664),
            (5, 742),
            (81, 759),
            (145, 784),
            (191, 812),
            (224, 836),
        ]
    ):
        path = f"M{580 - i * 12} {700 + i * 5} C370 {454 + i * 22} 228 {600 + i * 22} {x} {y}"
        sweep(c, path, [30, 114, 85, 48, 0], brush="dry" if i % 3 == 1 else "filbert")
        sweep(c, path, [3, 22, 12, 3, 0], SMOKE, "dry")
    sweep(c, "M658 750 C391 488 347 507 178 469", [51, 154, 84, 1], WHITE)
    sweep(c, "M652 751 C489 605 430 560 260 590", [72, 165, 84, 0], WHITE)
    sweep(c, "M625 723 Q430 626 199 667", [109, 120, 0], WHITE, "dry")
    sweep(c, "M583 722 Q359 551 261 557", [45, 17, 0], SMOKE, "dry")
    sweep(c, "M481 682 Q386 621 268 664", [15, 6, 0])
    sweep(c, "M528 631 Q397 453 191 456", [1, 8, 0])

    # Tail, belly, black neck, white nape and a pointed bill.
    sweep(c, "M605 733 Q376 801 234 911", [67, 153, 0])
    sweep(c, "M610 756 Q356 904 211 887", [94, 113, 0], brush="dry")
    sweep(c, "M683 676 C536 736 485 831 306 856", [24, 168, 139, 0], WHITE, "round")
    sweep(c, "M682 707 C572 837 478 816 336 894", [31, 106, 66, 0], WHITE)
    sweep(c, "M575 773 Q465 841 328 844", [30, 14, 0], SMOKE, "dry")
    sweep(c, "M578 751 C772 686 819 535 953 470", [91, 64, 45, 48], brush="round")
    sweep(c, "M572 722 C754 670 804 508 946 451", [91, 50, 25, 27], WHITE, "round")
    sweep(c, "M651 725 Q764 681 887 532", [14, 7, 0], brush="dry")
    sweep(c, "M906 491 Q942 437 982 454", [27, 69, 21], brush="round")
    sweep(c, "M888 473 Q934 421 972 445", [12, 29, 8], WHITE, "round")
    sweep(c, "M966 455 Q1061 413 1160 362", [26, 13, 0], brush="round")
    sweep(c, "M981 452 L1138 373", [4, 0], "#ebb15e", "round")

    # The nearer wing folds back across the disc. Keep each flight feather editable.
    sweep(c, "M606 734 Q1036 884 624 1210", [64, 217, 180, 0], SMOKE, "dry")
    for i, (x, y) in enumerate(
        [
            (405, 1116),
            (426, 1167),
            (476, 1161),
            (520, 1196),
            (587, 1219),
            (668, 1200),
            (707, 1218),
            (771, 1184),
            (846, 1157),
            (901, 1096),
            (963, 1042),
            (1069, 1055),
        ]
    ):
        path = f"M{622 + 14 * i} {783 + 4 * i} Q{684 + 38 * i} {969 - i * 2} {x} {y}"
        sweep(c, path, [34, 93, 86, 40, 0], brush="dry" if i % 3 == 0 else "filbert")
        sweep(c, path, [7, 15, 3, 0], SMOKE, "dry")
    sweep(c, "M545 718 Q855 659 983 951", [77, 179, 161, 0], WHITE, "round")
    sweep(c, "M539 726 Q848 768 858 999", [83, 225, 149, 0], WHITE)
    sweep(c, "M543 751 Q731 835 649 997", [83, 160, 0], WHITE)
    for x in range(637, 930, 47):
        sweep(c, f"M612 739 Q{x} 785 {x - 28} 1000", [58, 69, 0], WHITE, "dry")
    sweep(c, "M650 697 Q888 743 971 934", [0, 17, 1], SMOKE, "dry")
    sweep(c, "M739 663 Q908 738 944 886", [0, 35, 2], "#ada392", "dry")
    sweep(c, "M525 738 Q682 628 866 810", [1, 33, 0], "#bcb2a4", "dry")
    sweep(c, "M594 729 Q719 767 757 913", [0, 41, 0], SMOKE, "dry")
    sweep(c, "M617 778 Q698 853 676 934", [22, 11, 0], SMOKE, "dry")


def accents(c):
    sweep(c, "M916 451 Q947 423 970 443", [1, 18, 4], "#cd251c", "round")
    for size, color in [(14, "#ffc56a"), (9, BLACK), (3, WHITE)]:
        c.stroke([(954, 452)], color, size)
    sweep(c, "M882 914 Q823 1156 433 1235", [8, 28, 0], brush="dry")
    sweep(c, "M836 1004 Q726 1180 453 1244", [3, 8, 0])
    sweep(c, "M802 1051 Q767 1155 623 1219", [4, 8, 0], WHITE, "dry")
    for x, y, d in [
        (271, 725, 11),
        (125, 823, 9),
        (144, 829, 4),
        (375, 1148, 9),
        (417, 1129, 16),
        (429, 1150, 6),
        (359, 1166, 4),
        (953, 1159, 6),
    ]:
        c.stroke([(x, y)], BLACK, d * 0.65, angle=x % 87, aspect=0.8)


def build(project):
    c = Canvas(1200, 1600)
    bird = c.active
    paper = (SOURCES / "paper.html").read_text(encoding="utf-8")
    title = (SOURCES / "type.html").read_text(encoding="utf-8")
    ground = html_layers.put(c, "paper", paper, base=c.version, below=bird, strict=True)["layer"]
    with c.edit("丹顶鹤 · Crane"):
        c.configure(bird, name="墨羽 · Flight feathers")
        crane(c)
    text = html_layers.put(c, "type", title, base=c.version, above=bird, strict=True)["layer"]
    with c.edit("点睛 · Finishing touches"):
        tips = c.layer("飞白 · Dry brush", above=text)
        accents(c)
    c.save(project)
    return [ground, bird, text, tips]


def verify(folder):
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise ValueError("Choose a new or empty output directory")
    project = folder / "ink.photomind"
    layers = build(project)
    c = Canvas.open(project)
    before = c.version
    c.export(folder / "before.png")
    title = html_layers.source(c, "type")
    updated = title.replace("05.16", "05.23")
    assert updated != title
    html_layers.put(c, "type", updated, base=before, strict=True)
    after = c.version
    c.save()
    c = Canvas.open(project)
    assert [row["id"] for row in c.layers()] == layers
    strokes = [op for key in layers[1::2] for op in c.operations(key)]
    assert strokes and all(op["kind"] == "stroke" for op in strokes)
    # The lettering physically crosses feathers on both sides of the HTML layer.
    region = (350, 1080, 900, 1280)
    letters = c.read(region, layer=layers[2])[:, :, 3] > 0
    overlap = [
        int(np.count_nonzero(letters & (c.read(region, layer=key)[:, :, 3] > 0)))
        for key in layers[1::2]
    ]
    assert all(overlap), overlap
    diff = c.edit_report(before, within=(50, 1460, 465, 1550))
    assert [row["id"] for row in diff["layers"]] == [layers[2]]
    assert diff["pixels"]["count"] and not diff["pixels"]["outside"], diff
    final = c.snapshot()
    c.undo()
    assert c.version == before and html_layers.source(c, "type") == title
    c.redo()
    assert c.version == after and html_layers.source(c, "type") == updated
    assert not final.changes(c.snapshot())["count"]
    # Another editor changes only the Chinese title. The thin outline on the
    # English text exposed nondeterministic GPU tile rasterization on Windows.
    trial = c.draft()
    translated = updated.replace('id="title-zh">飞白', 'id="title-zh">墨舞')
    assert translated != updated
    html_layers.put(trial, "type", translated, base=trial.version, strict=True)
    title_diff = trial.edit_report(after, within=(0, 125, 550, 450))
    assert [row["id"] for row in title_diff["layers"]] == [layers[2]]
    assert title_diff["pixels"]["count"] and not title_diff["pixels"]["outside"], title_diff
    assert not final.changes(c.snapshot())["count"]
    c.export(folder / "ink.png")
    # A fresh interpreter must be able to export without importing the design plugin.
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
sys.modules["photomind_design"] = None
from impasto import Canvas
Canvas.open(sys.argv[1]).export(sys.argv[2])
""",
            str(project),
            str(folder / "host.png"),
        ],
        check=True,
    )
    for name in ["ink.png", "host.png"]:
        with Image.open(folder / name) as image:
            assert np.array_equal(np.asarray(image.convert("RGBA")), final.read())
    return {
        "layers": len(layers),
        "native_strokes": len(strokes),
        "title_overlap": overlap,
        "date_edit": diff["pixels"],
        "title_edit": title_diff["pixels"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    print(json.dumps(verify(parser.parse_args().destination), indent=2))
