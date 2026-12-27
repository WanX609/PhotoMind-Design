"""Exercise successive ATLAS revisions on a new copy, retaining all project history.

    python tools/soak.py atlas.photomind copy.photomind soak.jsonl --rounds 150 --interval 30

Run with the same installed SDK and plugin throughout. The first edit is at t=0.
At t=rounds*interval one last independent open checks the complete revision chain.
All timings are wall milliseconds unless a unit is included in the field name.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from functools import lru_cache
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from threading import Timer


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def elapsed(start):
    return round(1000 * (time.perf_counter() - start), 3)


def memory():
    """Sample this writer only, including the native renderer. No child processes."""
    if sys.platform != "win32":
        import resource

        unit = 1 if sys.platform == "darwin" else 1024
        return {"peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * unit}
    return windows_sampler()()


@lru_cache(maxsize=1)
def windows_sampler():
    import ctypes as ct
    from ctypes import wintypes

    class Counters(ct.Structure):
        _fields_ = [("size", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
            (name, ct.c_size_t)
            for name in (
                "peak",
                "working",
                "peak_paged",
                "paged",
                "peak_nonpaged",
                "nonpaged",
                "pagefile",
                "peak_pagefile",
                "private",
            )
        ]

    counters = Counters()
    counters.size = ct.sizeof(counters)
    get = ct.WinDLL("psapi", use_last_error=True).GetProcessMemoryInfo
    get.argtypes = (wintypes.HANDLE, ct.POINTER(Counters), wintypes.DWORD)

    def read():
        if not get(wintypes.HANDLE(-1), ct.byref(counters), counters.size):
            raise ct.WinError(ct.get_last_error())
        return {
            "rss_bytes": counters.working,
            "peak_rss_bytes": counters.peak,
            "private_commit_bytes": counters.private,
        }

    return read


def digest(path):
    hasher = sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            hasher.update(block)
    return hasher.hexdigest()


def fingerprint(package):
    root = Path(package.__file__).parent
    files = {
        file.relative_to(root).as_posix(): digest(file)
        for file in sorted(root.rglob("*"))
        if file.suffix in (".py", ".pyd", ".so")
    }
    return sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def mutation(n, original):
    """Alternate typography in both scripts, an accent swatch and an illustration move."""
    turn, offset = divmod(n - 1, 6)
    x, y, w, h = original["gullFar"]["box"]
    return (
        ("coverHeader", {"text": f"FIELD  STUDY     /     {turn + 2:02}"}),
        ("sample", {"text": f"示例数据   /   {1251 + turn:,} 人次"}),
        ("coverYear", {"text": str(2027 + turn)}),
        ("gullFar", {"box": [x + 1 + turn % 25, y, w, h]}),
        ("shareHeader", {"text": f"MOBILITY     /     FIG. {turn + 2:02}"}),
        ("footInk", {"fill": f"#FD{(85 + 7 * turn) % 256:02X}32"}),
    )[offset]


def envelope(doc, old, new):
    shift = 0
    for board in doc.template()["boards"]:
        if board["id"] == old["board"]:
            break
        shift += board["width"]
    x, y, w, h = old["box"]
    u, v, a, b = new["box"]
    return (shift + min(x, u), min(y, v), shift + max(x + w, u + a), max(y + h, v + b))


def bindings(doc):
    result = {}
    for layer in doc.canvas.layers():
        [op] = doc.canvas.operations(layer["id"])
        result[layer["name"]] = (layer["id"], op["id"])
    return result


def nodes(doc):
    return {node["id"]: node for node in doc.nodes()}


_STALE = """
import json, sys
sys.path[:0] = json.loads(sys.argv[1])
from impasto import Canvas, ConflictError
copy = Canvas.open(sys.argv[2], cache_mb=16)
print(copy.version, flush=True)
if sys.stdin.readline().strip() == "commit":
    copy.set_attachment("qa.stale", b"from a stale writer")
    try:
        copy.save()
    except ConflictError:
        print("rejected")
    else:
        raise RuntimeError("unexpectedly overwrote a newer revision")
"""


@contextmanager
def competitor(doc, enabled):
    if not enabled:
        yield
        return
    paths = json.dumps([os.path.abspath(item) for item in sys.path])
    command = [sys.executable, "-I", "-B", "-X", "utf8", "-c", _STALE, paths, doc.path]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as p:
        alarm = Timer(60, p.kill)
        alarm.start()
        try:
            require(p.stdout.readline().strip() == doc.version, "competing writer failed to open")
            yield
            expected = digest(doc.path)
            out, _ = p.communicate("commit\n", timeout=30)
            require(p.returncode == 0 and out.strip() == "rejected", "stale save was accepted")
            require(expected == digest(doc.path), "stale save altered project bytes")
        finally:
            alarm.cancel()
            if p.poll() is None:
                p.kill()


def reopen(doc, expected, history, frame):
    started = time.perf_counter()
    other = type(doc).open(doc.path)
    latency = elapsed(started)
    require(other.version == doc.version and nodes(other) == expected, "reopened objects differ")
    require([r["id"] for r in other.canvas.history()] == history, "history differs on disk")
    require(not other.check(deep=True), "deep verification failed")
    require(frame.changes(other.canvas.snapshot())["count"] == 0, "reopened RGBA differs")
    return {"open_ms": latency, "reopen_and_check_ms": elapsed(started)}


def verify(doc, previous, area, expected, history):
    current = doc.canvas.snapshot()
    delta = previous.changes(current, within=area)
    require(delta["inside"] > 0 and delta["outside"] == 0, "pixels changed outside target")
    start = time.perf_counter()
    doc.undo(base=history[-1])
    undo = elapsed(start)
    require(doc.version == previous.version, "undo revision mismatch")
    require(type(doc).info(doc.path)["revision"] == doc.version, "undo not persisted")
    require(previous.changes(doc.canvas.snapshot())["count"] == 0, "undo RGBA mismatch")
    start = time.perf_counter()
    doc.redo(base=previous.version)
    redo = elapsed(start)
    require(doc.version == history[-1], "redo revision mismatch")
    require(current.changes(doc.canvas.snapshot())["count"] == 0, "redo RGBA mismatch")
    return {
        "delta": delta,
        "undo_ms": undo,
        "redo_ms": redo,
        **reopen(doc, expected, history, current),
    }


def exercise(args, record):
    import impasto

    import photomind_design
    from photomind_design import Design

    sources = {"plugin": fingerprint(photomind_design), "host": fingerprint(impasto)}
    before = digest(args.source)
    with args.source.open("rb") as src, args.copy.open("xb") as dest:
        shutil.copyfileobj(src, dest)
    require(digest(args.copy) == before, "source changed while copying")
    doc = Design.open(args.copy)
    require(not doc.check(deep=True), "source failed deep preflight")
    original = nodes(doc)
    expected = original.copy()
    inventory = bindings(doc)
    history = [row["id"] for row in doc.canvas.history()]
    record(
        "start",
        source_sha256=before,
        source_code=sources,
        script_sha256=digest(Path(__file__)),
        python=sys.version,
        pid=os.getpid(),
        host_threads=os.getenv("RAYON_NUM_THREADS"),
        versions={p: version(p) for p in ("Pillow", "numpy", "skia-python", "uharfbuzz", "uniseg")},
        rounds=args.rounds,
        interval_s=args.interval,
        check_every=args.check_every,
        stale_every=args.stale_every,
        size=doc.canvas.size,
        objects=len(original),
        revision=doc.version,
        history=len(history),
        file_bytes=args.copy.stat().st_size,
        **memory(),
    )
    start, cpu_start = time.perf_counter(), time.process_time()
    for n in range(1, args.rounds + 1):
        time.sleep(max(0, start + (n - 1) * args.interval - time.perf_counter()))
        tick = time.perf_counter()
        inspect = n % args.check_every == 0 or n == args.rounds
        stale = n % args.stale_every == 0
        key, patch = mutation(n, original)
        old = expected[key]
        expected[key] = {**old, **patch}
        area = envelope(doc, old, expected[key])
        prior = doc.canvas.snapshot() if inspect else None
        old_pixels = doc.canvas.image(area).tobytes()
        with competitor(doc, stale):
            t = time.perf_counter()
            result = doc.apply({key: patch}, base=doc.version, label=f"ATLAS {n}", strict=True)
            edit = elapsed(t)
        require(result["changed"] == [key] and not result["issues"], "unexpected patch result")
        history.append(doc.version)
        t = time.perf_counter()
        preview = doc.preview(object_id=key, max_side=160)
        proof = elapsed(t)
        t = time.perf_counter()
        saved = Design.info(doc.path, only=key)
        info = elapsed(t)
        require(saved["revision"] == doc.version, "stale indexed read")
        require(all(saved["objects"][0][k] == v for k, v in patch.items()), "patch not stored")
        require(nodes(doc) == expected, "unexpected change to source objects")
        marks = bindings(doc)
        require(marks[key][0] == inventory[key][0], "target layer was replaced")
        require([k for k in marks if marks[k] != inventory[k]] == [key], "other marks changed")
        inventory = marks
        require(doc.canvas.image(area).tobytes() != old_pixels, "invisible edit")
        require(doc.canvas.summary()["history"] == len(history), "unexpected revision count")
        checks = verify(doc, prior, area, expected, history) if inspect else {}
        del prior
        record(
            "edit",
            n=n,
            seconds=round(time.perf_counter() - start, 3),
            revision=doc.version,
            target=key,
            patch=patch,
            history=len(history),
            file_bytes=args.copy.stat().st_size,
            cache_bytes=doc.canvas.render_stats()["cached_bytes"],
            apply_save_ms=edit,
            preview_ms=proof,
            info_ms=info,
            cycle_ms=elapsed(tick),
            preview_sha256=sha256(preview.tobytes()).hexdigest(),
            stale_rejected=stale,
            **checks,
            **memory(),
        )
    time.sleep(max(0, start + args.rounds * args.interval - time.perf_counter()))
    last = reopen(doc, expected, history, doc.canvas.snapshot())
    require(sources["plugin"] == fingerprint(photomind_design), "plugin changed during soak")
    require(sources["host"] == fingerprint(impasto), "SDK changed during soak")
    record(
        "complete",
        seconds=round(time.perf_counter() - start, 3),
        writer_cpu_s=round(time.process_time() - cpu_start, 3),
        history=len(history),
        revision=doc.version,
        rounds=args.rounds,
        copy_sha256=digest(doc.path),
        file_bytes=args.copy.stat().st_size,
        **last,
        **memory(),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for path in ("source", "copy", "log"):
        parser.add_argument(path, type=Path)
    parser.add_argument("--rounds", type=int, default=150)
    parser.add_argument("--interval", type=float, default=30)
    parser.add_argument("--check-every", type=int, default=7)
    parser.add_argument("--stale-every", type=int, default=29)
    args = parser.parse_args()
    if min(args.rounds, args.check_every, args.stale_every) < 1 or args.interval < 0:
        parser.error("positive counts and a nonnegative interval required")
    os.environ["IMPASTO_LIVE"] = "0"
    os.environ.setdefault("RAYON_NUM_THREADS", "2")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    with args.log.open("x", encoding="utf-8", buffering=1) as stream:

        def record(event, **row):
            stamp = datetime.now().astimezone().isoformat(timespec="milliseconds")
            stream.write(
                json.dumps({"time": stamp, "event": event, **row}, ensure_ascii=False) + "\n"
            )

        try:
            exercise(args, record)
        except BaseException as exc:
            record("error", kind=type(exc).__name__, message=str(exc))
            raise


if __name__ == "__main__":
    main()
