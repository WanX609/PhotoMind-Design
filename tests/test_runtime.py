"""The render deadline and process boundary do not require a browser install."""

import json
import os
import sys
from io import BytesIO
from time import monotonic

import pytest
from PIL import Image

from photomind_design import browser
from photomind_design.cli import main


@pytest.fixture
def worker(monkeypatch):
    """Substitute the program. Exercise the real pipes, deadline and cleanup."""
    popen = browser.subprocess.Popen
    children = []

    def install(script):
        def launch(args, **kwargs):
            assert args[1:] == ["-m", "photomind_design.browser"]
            program = (
                "import json, sys, time\n"
                "request = json.load(sys.stdin.buffer)\n"
                "def send(**msg): print(json.dumps(msg), flush=True)\n" + script
            )
            proc = popen([sys.executable, "-B", "-c", program], **kwargs)
            children.append(proc)
            return proc

        monkeypatch.setattr(browser.subprocess, "Popen", launch)
        return children

    return install


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ([], 15000),
        (["--scripts"], 15000),
        (["--scripts", "--paper"], 60000),
        (["--scripts", "--paper", "--timeout-ms", "15000"], 15000),
    ],
)
def test_cli_render_budget(monkeypatch, tmp_path, options, expected):
    source = tmp_path / "card.html"
    source.write_text("<p>Test</p>", encoding="utf-8")
    project = tmp_path / "card.photomind"
    calls = []

    def render(request, timeout_ms, scripts, paper):
        calls.append((timeout_ms, json.loads(request)[-1]))
        raise ValueError("stop before the browser")

    monkeypatch.setattr(browser, "_render", render)
    command = ["html", "put", str(project), "card", str(source), "--new", "40", "30"]
    assert main(command + options) == 2
    assert calls == [(expected, expected)]
    assert not project.exists()


def test_paper_deadline_is_explicit_and_script_runs_once(worker):
    children = worker(
        "send(stage='page readiness and preflight')\n"
        "import subprocess\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(12)'])\n"
        "time.sleep(12)"
    )
    start = monotonic()
    with pytest.raises(ValueError, match="timeout after 1500 ms.*preflight.*window.ready.*WebGL2"):
        browser.render_html("Test", 1, 1, scripts=True, paper=True, timeout_ms=1500)
    # The grandchild inherits the pipes. Leaked readers would wait for its full sleep.
    assert monotonic() - start < 6
    assert len(children) == 1 and children[0].poll() is not None


def test_slow_shutdown_does_not_discard_a_complete_capture(worker):
    data = BytesIO()
    Image.new("RGBA", (1, 1), "red").save(data, "PNG")
    png = data.getvalue()
    children = worker(
        "send(stage='screenshot')\n"
        f"send(issues=[], size={len(png)})\n"
        f"sys.stdout.buffer.write({png!r})\n"
        "sys.stdout.buffer.flush()\n"
        "time.sleep(12)"
    )
    start = monotonic()
    image, issues = browser.render_html("Test", 1, 1)
    assert monotonic() - start < 6
    assert not issues and image.getpixel((0, 0)) == (255, 0, 0, 255)
    assert len(children) == 1 and children[0].poll() is not None


def test_partial_capture_is_never_accepted(worker):
    worker("send(issues=[], size=1000)\nsys.stdout.buffer.write(b'partial')")
    with pytest.raises(ValueError, match="Incomplete HTML screenshot"):
        browser.render_html("Test", 1, 1)


@pytest.mark.skipif(os.name != "nt", reason="Windows file sharing")
def test_late_profile_unlock_delays_only_failed_cleanup(monkeypatch):
    waits = []
    monkeypatch.setattr(browser, "sleep", waits.append)
    with browser._profile() as clean:
        assert os.path.isdir(clean)
    assert waits == [] and not os.path.exists(clean)
    original = browser.TemporaryDirectory.cleanup

    def temporarily_busy(profile):
        if waits:
            original(profile)

    monkeypatch.setattr(browser.TemporaryDirectory, "cleanup", temporarily_busy)
    with browser._profile() as busy:
        assert os.path.isdir(busy)
    assert waits == [0.1] and not os.path.exists(busy)


def test_launch_error_identifies_the_interpreter_and_omits_repeated_flags(worker, monkeypatch):
    worker(
        "send(stage='Chromium launch')\n"
        r"send(error='Browser closed\n<launching> --user-data-dir=example\n"
        r"Call log:\n<launching> --user-data-dir=example\n"
        r"  - [pid=123] <process did exit: exitCode=2147483651, signal=null>')"
    )
    monkeypatch.setattr(browser, "_low_integrity", lambda: True)
    with pytest.raises(ValueError) as error:
        browser.render_html("Test", 1, 1)
    message = str(error.value)
    assert "Windows low integrity Python" in message and sys.executable in message
    assert "Browser closed" in message and "exitCode=2147483651" in message
    assert "--user-data-dir" not in message


@pytest.mark.skipif(os.name != "nt", reason="Windows Chromium startup diagnostic")
def test_fatal_gpu_startup_error_does_not_wait_for_the_deadline(worker, monkeypatch):
    monkeypatch.setattr(browser, "_low_integrity", lambda: False)
    worker(
        "send(stage='page creation')\n"
        'print("FATAL: GPU process isn\'t usable. Goodbye.", file=sys.stderr, flush=True)\n'
        "time.sleep(12)"
    )
    start = monotonic()
    with pytest.raises(ValueError, match="GPU process failed.*regular user.*temporary directory"):
        browser.render_html("Test", 1, 1)
    assert monotonic() - start < 6


def test_async_error_while_waiting_for_ready():
    source = """<script>
        window.ready = false;
        setTimeout(() => { throw Error("async oops") }, 50);
    </script>"""
    try:
        browser.render_html(source, 100, 100, scripts=True)
    except ValueError as exc:
        if str(exc).startswith("Install the HTML renderer"):
            pytest.skip(str(exc))
        assert "HTML script error:" in str(exc) and "async oops" in str(exc)
    else:
        pytest.fail("Expected the asynchronous script error")
