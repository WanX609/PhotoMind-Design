"""Explicit, offline rendering of one HTML layer. Reading a project never starts Chromium."""

import json
import os
import signal
import subprocess
import sys
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import ExitStack, contextmanager, suppress
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep

from PIL import Image

from .common import require

_URL = "https://photomind.invalid/"
_STARTUP = ("worker startup", "Playwright startup", "Chromium launch", "page creation")
_INSTALL = (
    "Install the HTML renderer with python -m pip install playwright. "
    "Run python -m playwright install chromium or set PHOTOMIND_BROWSER to a Chrome executable."
)


def render_timeout(timeout_ms, paper):
    if timeout_ms is None:
        return 60000 if paper else 15000
    require(type(timeout_ms) is int and 1000 <= timeout_ms <= 120000, "Invalid HTML timeout")
    return timeout_ms


def render_html(
    source: str,
    width: int,
    height: int,
    *,
    scripts=False,
    paper=False,
    timeout_ms=None,
) -> tuple[Image.Image, list[dict]]:
    """Capture the viewport at 1 CSS pixel per pixel. Enable scripts only for trusted HTML."""
    require(isinstance(source, str) and source.strip(), "Expected nonempty HTML source")
    require(len(source.encode("utf-8")) <= 16 << 20, "HTML source exceeds 16 MiB")
    require(
        all(type(n) is int and 1 <= n <= 8192 for n in (width, height))
        and width * height <= 16_000_000,
        "Expected an HTML viewport of 1–8192 px per side and up to 16 MP",
    )
    require(type(scripts) is bool and type(paper) is bool, "Expected boolean HTML options")
    require(not paper or scripts, "Paper requires trusted scripts")
    timeout_ms = render_timeout(timeout_ms, paper)
    # A page can wedge its renderer before a Playwright timeout fires. Own the driver
    # in a short-lived process so even an unresponsive script cannot wedge the editor.
    request = json.dumps([source, width, height, scripts, paper, timeout_ms], ensure_ascii=False)
    issues, png = _render(request.encode("utf-8"), timeout_ms, scripts, paper)
    with Image.open(BytesIO(png), formats=("PNG",)) as image:
        require(image.size == (width, height), "Unexpected HTML viewport size")
        return image.convert("RGBA"), issues


@contextmanager
def _process_tree(worker):
    # The Windows venv launcher may be yet another process above Python. Attach
    # the whole tree before sending input, so the driver cannot race assignment.
    if os.name == "nt":
        import ctypes
        from ctypes.wintypes import HANDLE

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.restype = HANDLE
        job = HANDLE(kernel.CreateJobObjectW(None, None))
        try:
            if not job or not kernel.AssignProcessToJobObject(job, HANDLE(worker._handle)):
                raise ValueError(
                    "Cannot manage the HTML renderer process tree in a Windows job. "
                    "Run as a regular user where child processes are permitted."
                ) from ctypes.WinError(ctypes.get_last_error())
            yield
        finally:
            stopping = worker.poll() is None
            if job:
                kernel.TerminateJobObject(job, 1)
                kernel.CloseHandle(job)
            if stopping:
                worker.kill()
    else:
        try:
            yield
        finally:
            if worker.poll() is None:
                # Playwright handles SIGTERM by closing its detached browser.
                with suppress(ProcessLookupError):
                    os.killpg(worker.pid, signal.SIGTERM)
                worker.kill()


@contextmanager
def _profile():
    # Windows can hold profile databases briefly even after the driver exits.
    # Wait only when cleanup of this render's own directory was incomplete.
    profile = TemporaryDirectory(prefix="pm-html-", ignore_cleanup_errors=True)
    try:
        yield profile.name
    finally:
        profile.cleanup()
        if os.name == "nt":
            for delay in (0.1, 0.25, 0.5):
                if not Path(profile.name).exists():
                    break
                sleep(delay)
                profile.cleanup()


def _low_integrity():
    """The terminal and its Python launcher can have different Windows tokens."""
    if os.name != "nt":
        return False
    import ctypes as ct

    api = ct.WinDLL("advapi32")
    # GetCurrentProcessToken pseudo-handle, TokenIntegrityLevel. The first
    # field of TOKEN_MANDATORY_LABEL points to a single-subauthority SID.
    label = ct.create_string_buffer(256)
    if not api.GetTokenInformation(ct.c_void_p(-4), 25, label, len(label), ct.byref(ct.c_ulong())):
        return False
    api.GetSidSubAuthority.restype = ct.POINTER(ct.c_ulong)
    rid = api.GetSidSubAuthority(ct.c_void_p.from_buffer(label), 0)
    return bool(rid and rid[0] < 0x2000)  # SECURITY_MANDATORY_MEDIUM_RID


def _startup_detail(detail):
    # Playwright repeats the full launch command in both browser and call logs.
    summary = detail.partition("\n")[0][:600]
    for line in detail.splitlines():
        if "<process did exit:" in line:
            return f"{summary} {line.split('<process did exit:', 1)[1].strip(' <>')[:120]}"
    return summary


def _hint(stage, scripts, paper):
    if stage in _STARTUP:
        if _low_integrity():
            return (
                f"Windows low integrity Python: {sys.executable}. "
                "Use a regular user Python environment outside the restricted workspace. "
                "Keep the Chromium sandbox enabled."
            )
        return (
            "Check that a regular user process can launch sandboxed Chromium and its "
            "child processes, and that the temporary directory is writable."
        )
    if stage == "screenshot":
        return "Check the Chromium graphics driver" + (" and WebGL2 for Paper." if paper else ".")
    if scripts:
        return "Check that inline scripts finish and set window.ready to true." + (
            " Check WebGL2 support for Paper." if paper else ""
        )
    return "Check embedded assets and document size."


def _render(request, timeout_ms, scripts, paper):
    stage = "worker startup"

    def exchange():
        nonlocal stage
        with suppress(BrokenPipeError), worker.stdin:
            worker.stdin.write(request)
        # The worker sends a framed response before closing Chromium. A stalled
        # browser shutdown must not discard a finished screenshot or script error.
        while line := worker.stdout.readline():
            message = json.loads(line)
            if "stage" in message:
                stage = message["stage"]
            elif "error" in message:
                detail = message["error"]
                if stage in _STARTUP and not detail.startswith(_INSTALL):
                    detail = (
                        f"HTML renderer failed during {stage}. "
                        f"{_hint(stage, scripts, paper)} {_startup_detail(detail)}"
                    )
                raise ValueError(detail)
            else:
                png = worker.stdout.read(message["size"])
                require(len(png) == message["size"], "Incomplete HTML screenshot")
                return message["issues"], png
        raise ValueError(f"HTML renderer exited during {stage}. {_hint(stage, scripts, paper)}")

    def watch_browser():
        # Restricted Windows sessions can leave new_page blocked even after
        # Chromium has logged a fatal GPU startup error. Ignore recoverable logs.
        for line in worker.stderr:
            if stage in _STARTUP and b"GPU process isn't usable" in line and b"FATAL:" in line:
                raise ValueError(
                    f"Chromium GPU process failed during {stage}. {_hint(stage, scripts, paper)}"
                )
        return result.result()

    with (
        _profile() as tmp,
        subprocess.Popen(
            [sys.executable, "-m", "photomind_design.browser"],
            cwd=Path(__file__).resolve().parents[1],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE if os.name == "nt" else subprocess.DEVNULL,
            env={
                **os.environ,
                "TMP": tmp,
                "TEMP": tmp,
                "TMPDIR": tmp,
                "DEBUG": "pw:browser" if os.name == "nt" else "",
            },
            start_new_session=os.name != "nt",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as worker,
        ThreadPoolExecutor(max_workers=2) as io,
        _process_tree(worker),
    ):
        result = io.submit(exchange)
        pending = [result]
        if worker.stderr is not None:
            pending.append(io.submit(watch_browser))
        done, _ = wait(pending, timeout=timeout_ms / 1000, return_when=FIRST_COMPLETED)
        if not done:
            raise ValueError(
                f"HTML render timeout after {timeout_ms} ms during {stage}. "
                f"{_hint(stage, scripts, paper)}"
            )
        if result in done:
            with suppress(subprocess.TimeoutExpired):
                worker.wait(timeout=0.5)
            return result.result()
        return done.pop().result()


def _launch(chromium, error, timeout, scripts):
    options = {"headless": True, "chromium_sandbox": True, "timeout": timeout}
    if not scripts:
        # GPU raster tiles can round unchanged antialiased text differently on reload.
        # Keep the default compositor and leave the scripted WebGL path unchanged.
        options["args"] = ["--disable-gpu-rasterization"]
    executable = os.environ.get("PHOTOMIND_BROWSER")
    if executable:
        require(Path(executable).is_file(), f"Invalid PHOTOMIND_BROWSER. {_INSTALL}")
        return chromium.launch(executable_path=executable, **options)
    # A Playwright install can contain just the headless shell. Try it before
    # falling back to standard Chrome/Edge channels, without downloading anything.
    for channel in (None, "chrome", "msedge"):
        try:
            return chromium.launch(channel=channel, **options)
        except error as exc:
            if "executable doesn't exist" not in str(exc).lower() and "not found" not in str(exc):
                raise
    raise ValueError(_INSTALL)


def _stage(name):
    print(json.dumps({"stage": name}), flush=True)


def _capture(source, width, height, scripts, paper, timeout, *, stack):
    _stage("Playwright startup")
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as exc:
        raise ValueError(_INSTALL) from exc
    # Enforce policy in HTTP headers before the first tag is parsed. The document
    # has an opaque origin, no popup/download/form permissions and no network.
    policy = (
        "default-src 'none'; base-uri 'none'; form-action 'none'; "
        "img-src data:; font-src data:; style-src 'unsafe-inline'; "
        + ("script-src 'unsafe-inline'; sandbox allow-scripts" if scripts else "sandbox")
    )
    script_failed = False
    served = False

    def on_error(error):
        nonlocal script_failed
        script_failed = True
        # An asynchronous exception may leave window.ready false forever.
        print(json.dumps({"error": f"HTML script error: {str(error)[:1000]}"}), flush=True)

    def intercept(route):
        nonlocal served
        if served or route.request.url != _URL or not route.request.is_navigation_request():
            route.abort()
            return
        served = True
        route.fulfill(
            content_type="text/html; charset=utf-8",
            headers={"Content-Security-Policy": policy, "X-DNS-Prefetch-Control": "off"},
            body=source,
        )

    playwright = stack.enter_context(sync_playwright())
    _stage("Chromium launch")
    browser = _launch(playwright.chromium, Error, timeout, scripts)
    stack.callback(browser.close)
    _stage("page creation")
    context = browser.new_context(
        viewport={"width": width, "height": height},
        java_script_enabled=scripts,
        offline=True,
        accept_downloads=False,
        service_workers="block",
        reduced_motion="reduce",
    )
    context.route("**/*", intercept)
    page = context.new_page()
    page.set_default_timeout(timeout)
    page.once("pageerror", on_error)
    if paper:
        from .paper import library

        # Playwright wraps init scripts. Expose the bundled local variable
        # explicitly before any inline author script can access it.
        page.add_init_script(script=library() + "\n;globalThis.Paper = Paper;")
    _stage("document load")
    page.goto(_URL)
    if not script_failed:
        _stage("page readiness and preflight")
        page.evaluate(_READY, scripts)
        if not script_failed:
            issues = page.evaluate(_PREFLIGHT)
            if issues is None:
                # A single string avoids Playwright's per-number serialization overhead.
                layout = json.dumps(_text_layout(page), separators=(",", ":"))
                issues = page.evaluate(_PREFLIGHT, layout)
    if not script_failed:
        _stage("screenshot")
        png = page.screenshot(omit_background=True, caret="hide")
    if script_failed:
        sys.exit(1)
    require(page.url.split("#")[0] == _URL, "HTML navigation is disabled")
    return issues, png


_READY = r"""
async scripts => {
    const frame = () => new Promise(requestAnimationFrame);
    // Playwright's wait_for_function uses eval, which our policy deliberately forbids.
    if (scripts) while (window.ready === false) await frame();
    await document.fonts.ready;
    await Promise.allSettled([...document.images].map(img => img.decode()));
    if (scripts) {
        // Let a script-driven canvas paint and the compositor present its frame.
        await frame();
        await frame();
    }
    for (const animation of document.getAnimations()) {
        animation.pause();
        animation.currentTime = 0;
    }
    for (const svg of document.querySelectorAll("svg")) {
        svg.pauseAnimations();
        svg.setCurrentTime(0);
    }
}
"""


def _text_layout(page):
    """Read Chromium's actual line breaks and generated text without editing the page."""
    session = page.context.new_cdp_session(page)
    try:
        snapshot = session.send("DOMSnapshot.captureSnapshot", {"computedStyles": []})
    finally:
        session.detach()
    document = snapshot["documents"][0]
    nodes, layout, boxes = (document[k] for k in ("nodes", "layout", "textBoxes"))
    strings = snapshot["strings"]
    # Match document.querySelectorAll("*") in light DOM order. Pseudo-elements
    # have their own layout objects but belong to the originating HTML element.
    pseudo = nodes["pseudoType"]
    types = {i: "::" + strings[v] for i, v in zip(pseudo["index"], pseudo["value"])}
    shadow = set(nodes["shadowRootType"]["index"])
    elements = {}
    for i, kind in enumerate(nodes["nodeType"]):
        if kind == 1 and i not in types and i not in shadow:
            elements[i] = len(elements)
    # Keep full strings in JavaScript. Offsets count UTF-16 units, not code points.
    pseudo_bounds = {}
    for i, node in enumerate(layout["nodeIndex"]):
        if node in types:
            pseudo_bounds.setdefault(node, layout["bounds"][i])
    runs = {}
    for i, index in enumerate(boxes["layoutIndex"]):
        if index not in runs:
            node = layout["nodeIndex"][index]
            owner = nodes["parentIndex"][node]
            text = layout["text"][index]
            if owner not in elements or text < 0 or node in shadow:
                continue
            runs[index] = [
                elements[owner],
                types.get(node),
                pseudo_bounds.get(node),
                strings[text],
                [],
            ]
        runs[index][-1].append([boxes["start"][i], boxes["length"][i], boxes["bounds"][i]])
    return list(runs.values())


_PREFLIGHT = Path(__file__).with_name("preflight.js").read_text(encoding="utf-8")


if __name__ == "__main__":
    with ExitStack() as stack:
        try:
            issues, png = _capture(*json.load(sys.stdin.buffer), stack=stack)
        except Exception as exc:  # noqa: BLE001 - return errors across the process boundary
            print(json.dumps({"error": str(exc)}), flush=True)
            sys.exit(1)
        print(json.dumps({"issues": issues, "size": len(png)}), flush=True)
        sys.stdout.buffer.write(png)
        sys.stdout.buffer.flush()
