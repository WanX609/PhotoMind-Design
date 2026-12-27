"""HTML layers for an existing or new native painting."""

from argparse import BooleanOptionalAction
from pathlib import Path

from impasto import Canvas
from impasto.files import is_project, publish

from . import html_layers
from .common import DEFAULT_CACHE_MB, require


def add_commands(commands):
    group = commands.add_parser("html", help="Place or update HTML between native paint layers")
    actions = group.add_subparsers(dest="action", required=True)
    info = actions.add_parser("info", help="List saved HTML layers without rendering")
    info.add_argument("project", type=Path)
    info.add_argument("--only", metavar="ID")
    info.add_argument("--stack", action="store_true", help="Include native layers bottom to top")

    source = actions.add_parser("source", help="Read the saved HTML without executing it")
    source.add_argument("project", type=Path)
    source.add_argument("id")
    source.add_argument("--output", type=Path, help="Write a new UTF-8 file instead of JSON text")

    put = actions.add_parser("put", help="Insert a layer or update its source in place")
    put.add_argument("project", type=Path)
    put.add_argument("id")
    put.add_argument("file", type=Path, metavar="SOURCE.html")
    rev = put.add_mutually_exclusive_group(required=True)
    rev.add_argument("--base", help="Exact revision to edit")
    rev.add_argument("--new", type=int, nargs=2, metavar=("WIDTH", "HEIGHT"), help="Create project")
    put.add_argument("--box", type=int, nargs=4, metavar=("X", "Y", "W", "H"))
    position = put.add_mutually_exclusive_group()
    position.add_argument("--above", help="Native layer ID or name on insertion")
    position.add_argument("--below", help="Native layer ID or name on insertion")
    put.add_argument(
        "--scripts", action=BooleanOptionalAction, help="Run trusted inline JavaScript"
    )
    put.add_argument(
        "--paper", action=BooleanOptionalAction, help="Expose offline window.Paper with --scripts"
    )
    put.add_argument(
        "--timeout-ms",
        type=int,
        help="Total render time in ms (1000–120000, default 15000 or 60000 for Paper)",
    )
    put.add_argument("--refresh", action="store_true", help="Render even if input is unchanged")
    put.add_argument("--strict", action="store_true", help="Reject preflight findings")
    put.add_argument("--dry-run", action="store_true", help="Do not save the project")
    put.add_argument("--proof", type=Path, help="New composite PNG for --dry-run")

    remove = actions.add_parser("remove", help="Remove an HTML layer or detach its source")
    remove.add_argument("project", type=Path)
    remove.add_argument("id")
    remove.add_argument("--base", required=True)
    remove.add_argument("--detach", action="store_true", help="Keep the native paint layer")


def execute(a):
    path = a.project
    require(is_project(path), "Choose a .photomind or .impasto project")
    if a.action == "info":
        if not a.stack:
            return html_layers.info(path, a.only)
        canvas = Canvas.open(path, cache_mb=DEFAULT_CACHE_MB)
        return {**html_layers.info(canvas, a.only), "stack": canvas.layers()}
    if a.action == "source":
        version, text = html_layers.read_source(path, a.id)
        result = {"revision": version, "id": a.id}
        if a.output:
            publish(a.output, lambda f: f.write(text.encode("utf-8")), False)
            return {**result, "output": str(a.output)}
        return {**result, "source": text}
    if a.action == "remove":
        canvas = Canvas.open(path, cache_mb=DEFAULT_CACHE_MB)
        result = html_layers.remove(canvas, a.id, base=a.base, detach=a.detach)
        canvas.save(path)
        return result

    if a.proof:
        require(a.dry_run and a.proof.suffix.lower() == ".png", "Use --dry-run with a PNG proof")
        require(not a.proof.exists(), "Choose a new proof path")
    if a.new:
        require(not path.exists(), "Choose a new project path")
        canvas = Canvas(*a.new, cache_mb=DEFAULT_CACHE_MB)
    else:
        canvas = Canvas.open(path, cache_mb=DEFAULT_CACHE_MB)
    with a.file.open("rb") as f:
        data = f.read(html_layers.MAX_SOURCE + 1)
    require(len(data) <= html_layers.MAX_SOURCE, "HTML source exceeds 16 MiB")
    if a.dry_run:
        canvas = canvas.draft()
    result = html_layers.put(
        canvas,
        a.id,
        data.decode("utf-8-sig"),
        base=canvas.version if a.new else a.base,
        box=a.box,
        above=a.above,
        below=a.below,
        scripts=a.scripts,
        paper=a.paper,
        strict=a.strict,
        timeout_ms=a.timeout_ms,
        refresh=a.refresh,
    )
    if a.dry_run:
        if a.proof:
            proof = canvas.image(max_side=800)
            publish(a.proof, lambda f: proof.save(f, "PNG"), False)
        result.update(revision=a.base, dry_run=True)
    elif result["changed"]:
        canvas.save(path)
    return result
