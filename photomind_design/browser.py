"""Explicit, offline rendering of one HTML layer. Reading a project never starts Chromium."""

import json
import os
import subprocess
import sys
from io import BytesIO
from pathlib import Path

from PIL import Image

from .common import require

_URL = "https://photomind.invalid/"
_INSTALL = (
    "Install the HTML renderer with python -m pip install playwright. "
    "Run python -m playwright install chromium or set PHOTOMIND_BROWSER to a Chrome executable."
)


def render_html(
    source: str,
    width: int,
    height: int,
    *,
    scripts=False,
    paper=False,
    timeout_ms=15000,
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
    require(type(timeout_ms) is int and 1000 <= timeout_ms <= 120000, "Invalid HTML timeout")
    # A page can wedge its renderer before a Playwright timeout fires. Own the driver
    # in a short-lived process so even an unresponsive script cannot wedge the editor.
    request = json.dumps([source, width, height, scripts, paper, timeout_ms], ensure_ascii=False)
    try:
        result = subprocess.run(
            [sys.executable, "-m", "photomind_design.browser"],
            cwd=Path(__file__).resolve().parents[1],
            check=False,
            input=request.encode("utf-8"),
            capture_output=True,
            timeout=timeout_ms / 1000,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"HTML render timeout after {timeout_ms} ms") from exc
    if result.returncode:
        detail = result.stderr.decode("utf-8", "replace").strip()
        raise ValueError(detail or f"HTML renderer exited with status {result.returncode}")
    issues, png = result.stdout.split(b"\n", 1)
    with Image.open(BytesIO(png), formats=("PNG",)) as image:
        require(image.size == (width, height), "Unexpected HTML viewport size")
        return image.convert("RGBA"), json.loads(issues)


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


def _capture(source, width, height, scripts, paper, timeout):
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
    script_error = None
    served = False

    def on_error(error):
        nonlocal script_error
        if script_error is None:
            script_error = str(error)[:1000]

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

    with sync_playwright() as playwright:
        browser = _launch(playwright.chromium, Error, timeout, scripts)
        try:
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
            page.on("pageerror", on_error)
            if paper:
                from .paper import library

                # Playwright wraps init scripts. Expose the bundled local variable
                # explicitly before any inline author script can access it.
                page.add_init_script(script=library() + "\n;globalThis.Paper = Paper;")
            page.goto(_URL)
            if script_error is None:
                issues = page.evaluate(_PREFLIGHT, scripts)
                png = page.screenshot(omit_background=True, caret="hide")
            if script_error is not None:
                raise ValueError(f"HTML script error: {script_error}")
            require(page.url.split("#")[0] == _URL, "HTML navigation is disabled")
            return issues, png
        finally:
            browser.close()


# Measure text runs rather than guessed boxes or every pair of DOM elements. A
# background, a frame around text, and inline formatting are not collisions.
_PREFLIGHT = r"""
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

    const issues = new Map(), runs = [], names = new Map();
    function name(el) {
        if (el.id) return el.id.slice(0, 128);
        if (!names.has(el)) names.set(el, el.localName + "-" + (names.size + 1));
        return names.get(el);
    }
    function report(code, el, other) {
        const row = {code, id: name(el)};
        if (other) row.other = name(other);
        if (issues.size < 512) issues.set(JSON.stringify(row), row);
    }
    function visible(el) {
        return el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true});
    }
    function offPage(rect) {
        return rect.left < -1 || rect.top < -1 ||
               rect.right > innerWidth + 1 || rect.bottom > innerHeight + 1;
    }
    for (const img of document.images) {
        if (!img.naturalWidth) report("missing-asset", img);
    }
    for (const el of document.querySelectorAll("image,link[rel~=stylesheet]")) {
        const url = el.getAttribute("href") || el.getAttribute("xlink:href");
        if (url && (el.localName === "link" || !/^(#|data:)/i.test(url))) {
            report("missing-asset", el);
        }
    }
    for (const el of document.querySelectorAll("*")) {
        const bg = getComputedStyle(el).backgroundImage;
        if (/url\("(?!data:|#)/i.test(bg)) report("missing-asset", el);
    }
    for (const el of document.querySelectorAll("img,canvas,svg,video")) {
        if (visible(el) && offPage(el.getBoundingClientRect())) report("viewport-overflow", el);
    }
    const walker = document.createTreeWalker(document.body || document, NodeFilter.SHOW_TEXT);
    const range = new Range();
    while (walker.nextNode()) {
        const node = walker.currentNode, el = node.parentElement;
        if (!node.data.trim() || !visible(el) || el.closest("script,style,svg")) continue;
        range.selectNodeContents(node);
        for (const line of range.getClientRects()) {
            if (!line.width || !line.height) continue;
            let {left, right, top, bottom} = line;
            for (let p = el; p && p !== document.documentElement; p = p.parentElement) {
                const style = getComputedStyle(p);
                if (style.display === "inline" || style.display === "contents") continue;
                const clipX = style.overflowX !== "visible", clipY = style.overflowY !== "visible";
                const nowrap = style.whiteSpace === "nowrap";
                if (!(clipX || clipY || nowrap)) continue;
                const box = p.getBoundingClientRect();
                if (((clipX || nowrap) && (left < box.left - 1 || right > box.right + 1)) ||
                    (clipY && (top < box.top - 1 || bottom > box.bottom + 1))) {
                    report("overflow", p);
                }
                if (clipX) {
                    left = Math.max(left, box.left);
                    right = Math.min(right, box.right);
                }
                if (clipY) {
                    top = Math.max(top, box.top);
                    bottom = Math.min(bottom, box.bottom);
                }
            }
            if (right <= left || bottom <= top) continue;
            const rect = {left, right, top, bottom, height: bottom - top};
            if (offPage(rect)) report("viewport-overflow", el);
            if (bottom > 0 && right > 0 && left < innerWidth && top < innerHeight) {
                runs.push({el, rect});
            }
        }
    }
    let active = [];
    for (const {el, rect} of runs.sort((a, b) => a.rect.top - b.rect.top)) {
        if (issues.size >= 512) break;
        active = active.filter(r => r.rect.bottom > rect.top + 1);
        for (const {el: other, rect: box} of active) {
            if (el.contains(other) || other.contains(el)) continue;
            const w = Math.min(rect.right, box.right) - Math.max(rect.left, box.left);
            const h = Math.min(rect.bottom, box.bottom) - rect.top;
            if (w > 1 && h > .3 * Math.min(rect.height, box.height)) report("overlap", el, other);
        }
        active.push({el, rect});
    }
    return [...issues.values()];
}
"""


if __name__ == "__main__":
    try:
        issues, png = _capture(*json.load(sys.stdin.buffer))
    except Exception as exc:  # noqa: BLE001 - return browser errors across the process boundary
        sys.stderr.buffer.write(str(exc).encode("utf-8", "replace"))
        sys.exit(1)
    sys.stdout.buffer.write(json.dumps(issues).encode("ascii") + b"\n")
    sys.stdout.buffer.write(png)
