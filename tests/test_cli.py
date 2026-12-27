"""A proposal reports indirect edits without making a disk revision."""

import json

from PIL import Image

from photomind_design.cli import main


def test_review_and_approve(capsys, tmp_path):
    def run(*args, status=0):
        assert main(list(map(str, args))) == status
        capture = capsys.readouterr()
        return json.loads(capture.err if status == 2 else capture.out)

    template = tmp_path / "card.json"
    paper = tmp_path / "card.photomind"
    patch = tmp_path / "patch.json"
    proof = tmp_path / "proposal.png"
    template.write_text(
        json.dumps(
            {
                "boards": [{"id": "poster", "width": 520, "height": 320}],
                "nodes": [
                    {
                        "id": "headline",
                        "type": "text",
                        "box": [20, 20, 400, 52],
                        "size": 32,
                        "text": "Open",
                    },
                    {
                        "id": "rule",
                        "type": "rect",
                        "box": [0, 0, 400, 4],
                        "pin": {"to": "headline", "x": "left", "y": "after", "dy": 6},
                    },
                ],
            }
        )
    )
    rev = run("new", paper, template, "--strict")["revision"]
    details = run("measure", paper, "headline")
    assert details["lines"][0]["fonts"] and details["lines"][0]["advance"] > 0
    assert run("info", paper, "--only", "rule")["revision"] == rev
    patch.write_text(json.dumps({"changes": {"headline": {"box": [30, 46, 400, 52]}}}))
    before = paper.read_bytes()
    args = ("patch", paper, patch, "--base", rev)
    proposal = run(*args, "--dry-run", "--proof", proof)
    assert paper.read_bytes() == before
    assert proposal["revision"] == rev and proposal["changed"] == ["headline", "rule"]
    result = run(*args, "--strict")
    assert result["revision"] != rev and result["issues"] == []
    assert run("diff", paper, rev)["objects"] == proposal["objects"]
    actual = tmp_path / "actual.png"
    run("export", paper, actual)
    with Image.open(proof) as image, Image.open(actual) as output:
        assert image.tobytes() == output.tobytes()
    assert run(*args, status=2)["error"] == "ConflictError"
    patch.write_text(json.dumps({"changes": {"headline": {"text": "Bad", "size": 195}}}))
    failure = run("patch", paper, patch, "--base", result["revision"], "--strict", status=2)
    assert {"id": "headline", "code": "overflow"} in failure["issues"]
    assert run("check", paper, "--deep") == {"revision": result["revision"], "issues": []}
