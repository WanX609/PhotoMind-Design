"""CLI handoff using a native project."""

import json
import os
import subprocess
import sys

from impasto import Canvas
from PIL import Image

from photomind_design import browser
from photomind_design.cli import main


def test_windows_pipe_preserves_unicode_layer_names(tmp_path):
    if sys.platform != "win32":
        return
    project = tmp_path / "cover.photomind"
    canvas = Canvas(32, 32)
    canvas.configure(name="小麦 · café 🌾")
    canvas.save(project)
    output = subprocess.check_output(
        [sys.executable, "-m", "photomind_design", "html", "info", project, "--stack"],
        env={**os.environ, "PYTHONIOENCODING": "gbk"},
    )
    assert json.loads(output.decode("utf-8"))["stack"][0]["name"] == "小麦 · café 🌾"


def test_html_handoff(monkeypatch, capsys, tmp_path):
    def render(text, w, h, **options):
        issues = [{"code": "overflow"}] if text == "long" else []
        return Image.new("RGBA", (w, h), "red" if text == "初稿" else "blue"), issues

    monkeypatch.setattr(browser, "render_html", render)

    def run(*args, status=0):
        assert main(["html", *map(str, args)]) == status
        streams = capsys.readouterr()
        return json.loads(streams.err if status else streams.out)

    project, text = tmp_path / "poster.photomind", tmp_path / "title.html"
    create = ("put", project, "title", text, "--new", 40, 30, "--box", 1, 2, 22, 24)
    text.write_text("long", encoding="utf-8")
    assert run(*create, "--strict", status=2)["issues"][0]["code"] == "overflow"
    assert run(*create, "--dry-run")["dry_run"]
    run(*create, "--paper", status=2)
    assert not project.exists()
    text.write_text("初稿", encoding="utf-8-sig")
    new = run(*create)
    rev = new["revision"]
    stack = run("info", project, "--stack")
    assert len(stack["stack"]) == 2 and stack["stack"][-1]["id"] == new["layer"]
    assert run("info", project, "--only", "title")["layers"][0]["box"] == [1, 2, 22, 24]
    run(*create, status=2)
    assert not run("put", project, "title", text, "--base", rev)["changed"]
    assert run("source", project, "title")["source"] == "初稿"
    copy = tmp_path / "editable.html"
    assert run("source", project, "title", "--output", copy)["revision"] == rev
    assert copy.read_bytes() == "初稿".encode()
    run("source", project, "title", "--output", copy, status=2)
    copy.write_text("二稿", encoding="utf-8")
    change = ("put", project, "title", copy, "--base", rev)
    proof = tmp_path / "draft.png"
    assert run(*change, "--dry-run", "--proof", proof)["revision"] == rev
    with Image.open(proof) as image:
        assert image.getpixel((4, 6))[:3] == (0, 0, 255)
    assert Canvas.open(project).sample(4, 6)[:3] == (255, 0, 0)
    response = run(*change)
    assert response["layer"] == new["layer"] and response["revision"] != rev
    assert run(*change, status=2)["error"] == "ConflictError"
    other = run(
        "put", project, "paper", text, "--base", response["revision"], "--below", new["layer"]
    )
    run("remove", project, "title", "--base", other["revision"], "--detach")
    assert Canvas.open(project).sample(4, 6)[:3] == (0, 0, 255)
    final = run("info", project, "--stack")
    assert [row["id"] for row in final["layers"]] == ["paper"]
    assert final["stack"][1]["id"] == other["layer"]
