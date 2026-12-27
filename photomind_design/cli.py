"""JSON CLI. Project paths and local imports are always supplied by the caller."""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from impasto import Canvas, ConflictError
from impasto.files import publish

from .common import PreflightError


def _parser():
    from .html_cli import add_commands

    p = argparse.ArgumentParser(prog="pm-design", description=__doc__)
    commands = p.add_subparsers(dest="cmd", required=True)
    add_commands(commands)
    for action, description in {
        "new": "Create PROJECT from TEMPLATE.json",
        "info": "Read revision and object frames without loading pixels",
        "measure": "Get shaped lines, ink bounds, baselines and font use for one text object",
        "diff": "Report changed objects and affected frames relative to a revision",
        "check": "List preflight issues (exit 1 on findings)",
        "patch": "Commit PATCH.json against an exact revision",
        "preview": "Render a small proof, optionally around one object",
        "export": "Write a new PNG, PSD, SVG or PDF",
        "edit": "Open the local object editor",
        "undo": "Undo one saved revision",
        "redo": "Redo one saved revision",
        "fonts": "List available font files",
    }.items():
        sub = commands.add_parser(action, help=description)
        if action != "fonts":
            sub.add_argument("project", type=Path)
        if action in ("new", "patch"):
            sub.add_argument("json", type=Path)
            sub.add_argument("--image", metavar="ALIAS=PATH", action="append", default=[])
            sub.add_argument(
                "--strict", action="store_true", help="Abort on overlap or text issues"
            )
        if action == "measure":
            sub.add_argument("id")
        if action == "diff":
            sub.add_argument("since")
        if action in ("patch", "undo", "redo"):
            sub.add_argument("--base", required=True)
        if action == "patch":
            sub.add_argument("--dry-run", action="store_true", help="Inspect a detached draft")
            sub.add_argument("--proof", type=Path, help="New PNG of the sheet, with --dry-run")
        if action in ("preview", "export"):
            sub.add_argument("output", type=Path)
            sub.add_argument("--board")
        if action == "check":
            sub.add_argument("--deep", action="store_true", help="Verify each layer and asset")
        if action in ("preview", "info"):
            sub.add_argument("--only", metavar="OBJECT_ID")
        if action == "preview":
            sub.add_argument("--size", type=int, default=640)
    return p


def _execute(a):
    if not hasattr(Canvas, "peek_attachment"):
        raise RuntimeError("Install the attachment-capable PhotoMind SDK. See README.md.")
    if a.cmd == "html":
        from .html_cli import execute

        return execute(a)
    from .project import Design

    if a.cmd == "fonts":
        from .render import fonts

        return {"fonts": fonts()}
    path = a.project
    if a.cmd == "edit":
        from .editor import run

        run(path)
        return None
    if a.cmd == "info":
        return Design.info(path, only=a.only)
    if a.cmd == "measure":
        from .typography import measure

        doc = Design.info(path, only=a.id)
        return {"revision": doc["revision"], "id": a.id, **measure(doc["objects"][0])}
    if a.cmd in ("new", "patch"):
        if a.json.stat().st_size > 2 << 20:
            raise ValueError("Input exceeds 2 MiB")
        payload = json.loads(a.json.read_text(encoding="utf-8-sig"))
        images = dict(item.split("=", 1) for item in a.image)
        if len(images) != len(a.image):
            raise ValueError("Duplicate asset alias")
        if a.cmd == "new":
            d = Design.create(path, payload, images=images, strict=a.strict)
            return {"revision": d.version, "issues": d.check()}
        if not isinstance(payload, dict) or payload.keys() - {
            "changes",
            "components",
            "add",
            "remove",
            "label",
        }:
            raise ValueError("Expected changes, components, add, remove and/or label")
        if a.proof and (not a.dry_run or a.proof.suffix.lower() != ".png"):
            raise ValueError("--proof requires --dry-run and a PNG path")
        d = Design.open(path)
        if a.dry_run:
            d = d.draft()
        report = d.apply(
            payload.pop("changes", {}), base=a.base, images=images, strict=a.strict, **payload
        )
        if a.dry_run:
            if a.proof:
                proof = d.canvas.image(max_side=800)
                publish(a.proof, lambda f: proof.save(f, "PNG"), False)
            report.update(dry_run=True, revision=a.base, objects=d.diff(a.base)["objects"])
        return report
    d = Design.open(path)
    if a.cmd == "diff":
        return d.diff(a.since)
    if a.cmd == "check":
        return {"revision": d.version, "issues": d.check(deep=a.deep)}
    if a.cmd == "preview":
        if not 1 <= a.size <= 8192 or a.output.suffix.lower() != ".png":
            raise ValueError("Choose a PNG preview and size 1–8192")
        image = d.preview(a.board, object_id=a.only, max_side=a.size)
        publish(a.output, lambda f: image.save(f, "PNG"), False)
    elif a.cmd == "export":
        d.export(a.output, board=a.board)
    else:
        getattr(d, a.cmd)(base=a.base)
    return {"revision": d.version}


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        result = _execute(args)
    except ModuleNotFoundError as e:
        if e.name not in {"skia", "uharfbuzz", "uniseg"}:
            raise
        message = (
            "Install template support with python -m pip install 'photomind-design[templates]'"
        )
        print(json.dumps({"error": "MissingDependency", "message": message}), file=sys.stderr)
        return 2
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        ConflictError,
        RuntimeError,
        OSError,
        sqlite3.Error,
    ) as e:
        error = {"error": type(e).__name__, "message": str(e)}
        if isinstance(e, PreflightError):
            error["issues"] = e.issues
        print(json.dumps(error), file=sys.stderr)
        return 2
    if result is not None:
        # A Windows pipe may use GBK while PowerShell reads UTF-8. JSON escapes
        # survive either decoder. Keep Unicode readable in interactive terminals.
        escape = sys.platform == "win32" and not sys.stdout.isatty()
        print(json.dumps(result, ensure_ascii=escape, separators=(",", ":")))
    return int(args.cmd == "check" and bool(result["issues"]))
