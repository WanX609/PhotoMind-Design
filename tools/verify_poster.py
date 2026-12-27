"""Audit every revision of the four-step Earthrise handoff, without writing to it."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

import numpy as np
from impasto import Canvas

from photomind_design import Design
from photomind_design.layout import resolve
from photomind_design.project import SOURCE


def digest(image):
    return sha256(image.tobytes()).hexdigest()


def verify(path):
    changes = [
        {"title"},
        {"date"},
        {"hero"},
        {"arc", "origin", "crossLeft", "crossRight", "archive", "credit"},
    ]
    canvas = Canvas.open(path)
    history = canvas.history()
    assert len(history) == 6 and history[-1]["current"]
    original = history[1]["id"]
    before = canvas.image(revision=original)
    data = json.loads(canvas.attachment(SOURCE, revision=original))
    assert len(data["records"]) == 23
    rows = []
    for step, expected in zip(history[2:], changes, strict=True):
        key = step["id"]
        after = canvas.image(revision=key)
        new = json.loads(canvas.attachment(SOURCE, revision=key))
        old_nodes, new_nodes = resolve(data["template"]), resolve(new["template"])
        assert old_nodes.keys() == new_nodes.keys()
        assert {k for k in old_nodes if old_nodes[k] != new_nodes[k]} == expected
        assert {k for k in data["records"] if data["records"][k] != new["records"][k]} == expected
        assert all(new["records"][k]["layer"] == v["layer"] for k, v in data["records"].items())
        changed = (np.asarray(before) != np.asarray(after)).any(axis=2)
        total = int(changed.sum())
        allowed = np.zeros_like(changed)
        for k in expected:
            for node in [old_nodes[k], new_nodes[k]]:
                x, y, w, h = node["box"]
                allowed[y : y + h, x : x + w] = True
        outside = int((changed & ~allowed).sum())
        assert total > 0 and not outside
        rows.append(
            {
                "revision": key,
                "changed": sorted(expected),
                "preserved": len(old_nodes) - len(expected),
                "pixels": total,
                "outside": outside,
                "rgba": digest(after),
            }
        )
        data, before = new, after
    check = Design.open(path).check(deep=True)
    assert not check, check
    for row in reversed(history[1:-1]):
        canvas.undo()
        assert canvas.version == row["id"]
        assert digest(canvas.image()) == digest(canvas.image(revision=row["id"]))
    for row in rows:
        canvas.redo()
        assert canvas.version == row["revision"] and digest(canvas.image()) == row["rgba"]
    assert Canvas.open(path).version == canvas.version
    return {
        "size": list(canvas.size),
        "objects": len(data["records"]),
        "revisions": len(history),
        "start": original,
        "rounds": rows,
        "check": check,
        "bytes": path.stat().st_size,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", type=Path)
    print(json.dumps(verify(p.parse_args().project), indent=2))
