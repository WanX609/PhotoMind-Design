"""Automated UI handoff on a private Win32 desktop. Takes a writable QA poster copy."""

import ctypes as c
import json
import subprocess
import sys
import uuid
from ctypes import wintypes as w
from pathlib import Path


def check(path, desktop):
    import tkinter as tk

    from photomind_design import Design
    from photomind_design.editor import Editor

    name = c.create_unicode_buffer(256)
    handle = user.GetThreadDesktop(kernel.GetCurrentThreadId())
    assert user.GetUserObjectInformationW(w.HANDLE(handle), 2, name, c.sizeof(name), None)
    assert name.value == desktop
    window = tk.Tk()
    try:
        form = Editor(window, path)
        form.error = lambda error: (_ for _ in ()).throw(error)
        window.update()
        form.selector.current(next(i for i, n in enumerate(form.nodes) if n["id"] == "date"))
        form.select()
        window.update()
        assert form.content.winfo_ismapped() and form.save_button.winfo_ismapped()
        assert form.values()["text"] == "05.01 – 06.18"
        old = form.base
        original = form.proof.tobytes()
        window.geometry("820x620")
        form.content.delete("1.0", "end")
        form.content.insert("1.0", "05.16 – 07.04")
        window.update()
        assert form.preview_button.winfo_ismapped() and form.save_button.winfo_ismapped()
        form.preview_button.invoke()
        window.update()
        proof = form.proof.tobytes()
        assert original != proof and form.trial_nodes and "date" in form.targets
        assert form.base == Design.open(path).version == old
        form.preview_button.invoke()
        window.update()
        assert form.proof.tobytes() == original and form.trial_nodes is None
        assert form.values()["text"] == "05.16 – 07.04"
        form.preview_button.invoke()
        form.content.insert("end-1c", "!")
        window.update()
        assert form.trial_nodes is None and form.proof.tobytes() == original
        form.content.delete("end-2c", "end-1c")
        window.update()
        form.preview_button.invoke()
        window.update()
        assert form.proof.tobytes() == proof and Design.open(path).version == old
        form.save_button.invoke()
        window.update()
        after = form.base
        assert old != after and form.values()["text"] == "05.16 – 07.04"
        assert form.trial_nodes is None and form.proof.tobytes() == proof
        form.navigate("undo")
        assert form.base == old
        form.navigate("redo")
        assert form.base == after and Design.open(path).version == after
        print(json.dumps({"id": "date", "desktop": desktop, "before": old, "after": after}))
    finally:
        window.destroy()


def isolated(path):
    class Startup(c.Structure):
        _fields_ = [
            ("cb", w.DWORD),
            ("unused", w.LPWSTR),
            ("desktop", w.LPWSTR),
            ("padding", c.c_byte * 80),
        ]

    class Child(c.Structure):
        _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]

    name = "PMDesignQA" + uuid.uuid4().hex
    user.CreateDesktopW.restype = w.HANDLE
    desktop = user.CreateDesktopW(name, None, None, 0, 0x1FF, None)
    assert desktop, c.get_last_error()
    try:
        startup = Startup(c.sizeof(Startup), None, name)
        child = Child()
        argv = [sys.executable, "-B", "-X", "utf8", __file__, str(path), name]
        cmd = c.create_unicode_buffer(subprocess.list2cmdline(argv))
        assert kernel.CreateProcessW(
            sys.executable, cmd, None, None, True, 0, None, None, c.byref(startup), c.byref(child)
        ), c.get_last_error()
        kernel.CloseHandle(w.HANDLE(child.thread))
        process = w.HANDLE(child.process)
        try:
            if kernel.WaitForSingleObject(process, 60000):
                kernel.TerminateProcess(process, 1)
                raise TimeoutError("UI test exceeded 60 s")
            status = w.DWORD()
            assert kernel.GetExitCodeProcess(process, c.byref(status))
            return status.value
        finally:
            kernel.CloseHandle(process)
    finally:
        user.CloseDesktop(w.HANDLE(desktop))


if __name__ == "__main__":
    user = c.WinDLL("user32", use_last_error=True)
    kernel = c.WinDLL("kernel32", use_last_error=True)
    user.GetThreadDesktop.restype = w.HANDLE
    if len(sys.argv) == 2:
        raise SystemExit(isolated(Path(sys.argv[1])))
    check(*sys.argv[1:])
