"""Optional desktop inspector. Importing the package never starts or imports Tk."""

import sqlite3
from pathlib import Path
from uuid import uuid4

_BOX = ("x", "y", "w", "h")
_EDIT_ERRORS = (ValueError, RuntimeError, OSError, KeyError, TypeError, sqlite3.Error)
_PIN = {"dx": "ΔX", "dy": "ΔY", "column": "列 Col", "span": "跨 Span"}


def fields(node):
    """Only expose applicable fields. Preserve text exactly, including blank lines."""
    values = dict(zip(_BOX, map(str, node["box"]), strict=True))
    pin = node.get("pin", {})
    for axis in ("x", "y"):
        if axis in pin:
            del values[axis]
            values["d" + axis] = str(pin.get("d" + axis, 0))
    if "column" in pin:
        del values["x"], values["w"]
        values.update(column=str(pin["column"]), span=str(pin.get("span", 1)))
    if node["type"] != "image":
        values["fill"] = node.get("fill", "#000000")
    if node["type"] == "text":
        values.update(font=node.get("font", ""), size=str(node["size"]), text=node["text"])
    return values


def submit(design, base, node, values, photo=None):
    """Translate the form into one sparse patch for the public design API."""
    if node.get("locked"):
        raise ValueError("对象已锁定 / Object locked")
    original = fields(node)
    if original.keys() != values.keys():
        raise ValueError("表单与对象不符 / Mismatched fields")
    change = {}
    images = {}
    box = list(node["box"])
    for key, value in values.items():
        if value == original[key]:
            continue
        if key in _BOX:
            box[_BOX.index(key)] = int(value)
        elif key in _PIN:
            change.setdefault("pin", node["pin"].copy())[key] = int(value)
        else:
            change[key] = int(value) if key == "size" else value
    if min(box[2:]) < 1 or change.get("size", 1) < 1:
        raise ValueError("尺寸必须为正整数 / Dimensions must be positive")
    if box != list(node["box"]):
        change["box"] = box
    if photo is not None:
        if node["type"] != "image":
            raise ValueError("请选择图片对象 / Select an image object")
        # A new key avoids changing every use of an existing shared asset.
        key = "photo-" + uuid4().hex[:12]
        change["asset"] = key
        images[key] = photo
    if not change:
        return None
    return design.apply({node["id"]: change}, base=base, images=images, label="Edit " + node["id"])


class Editor:
    """One saved revision at a time. Pending fields stay local until Save."""

    def __init__(self, root, path):
        import tkinter as tk
        from tkinter import messagebox, ttk

        self.root, self.path = root, Path(path)
        self.dialog = messagebox
        self.node = self.photo = self.proof = None
        self.preview_job = self.viewport = None
        self.trial_nodes = None
        root.title(f"{self.path.name} · PhotoMind Design")
        root.geometry("1060x720")
        root.minsize(820, 620)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Control-s>", self.save)
        root.bind("<Control-r>", self.refresh)

        bar = ttk.Frame(root, padding=10)
        bar.pack(fill="x")
        self.revision = ttk.Label(bar)
        self.revision.pack(side="left")
        for caption, command in (
            ("刷新 Reload", self.refresh),
            ("重做 Redo", lambda: self.navigate("redo")),
            ("撤销 Undo", lambda: self.navigate("undo")),
        ):
            ttk.Button(bar, text=caption, command=command).pack(side="right", padx=3)
        self.status = ttk.Label(root, padding=8, anchor="w", wraplength=800)
        self.status.pack(side="bottom", fill="x")
        panel = ttk.Frame(root, padding=(16, 6, 16, 0))
        panel.pack(side="right", fill="y")
        ttk.Label(panel, text="画板 / 对象    Board / Object").pack(anchor="w")
        self.selector = ttk.Combobox(panel, width=39, state="readonly")
        self.selector.pack(fill="x", pady=(5, 10))
        self.selector.bind("<<ComboboxSelected>>", self.select)
        self.inspector = ttk.Frame(panel)
        self.inspector.pack(fill="x")
        actions = ttk.Frame(panel)
        actions.pack(fill="x", pady=8)
        self.preview_button = ttk.Button(actions, command=self.toggle_preview)
        self.preview_button.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.save_button = ttk.Button(actions, text="保存 Save  Ctrl+S", command=self.save)
        self.save_button.pack(side="right", fill="x", expand=True)
        ttk.Separator(panel).pack(fill="x", pady=6)
        self.summary = ttk.Label(panel)
        self.summary.pack(anchor="w", pady=4)
        self.issues = tk.Listbox(
            panel, height=5, width=37, bd=0, activestyle="none", exportselection=False
        )
        self.issues.pack(fill="both", expand=True)
        self.issues.bind("<<ListboxSelect>>", self.jump_to_issue)
        self.canvas = tk.Canvas(root, bg="#E5E4DF", highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self.resize)
        self.canvas.bind("<Button-1>", self.pick_object)
        self.refresh()

    def values(self):
        result = {key: widget.get() for key, widget in self.entries.items()}
        if self.content is not None:
            result["text"] = self.content.get("1.0", "end-1c")
        return result

    def dirty(self):
        return self.node is not None and (
            self.photo is not None or self.values() != fields(self.node)
        )

    def can_leave(self):
        return not self.dirty() or self.dialog.askyesno(
            "PhotoMind Design", "放弃未保存的修改？\nDiscard unsaved edits?", parent=self.root
        )

    def close(self):
        if self.can_leave():
            self.root.destroy()

    def error(self, exc):
        self.dialog.showerror(
            "PhotoMind Design",
            f"{exc}\n\n如有版本冲突，请先保留输入，再刷新。\n"
            "If the revision changed, copy your edits before reloading.",
            parent=self.root,
        )

    def refresh(self, event=None):
        from .project import Design

        if not self.can_leave():
            return
        try:
            self.design = Design.open(self.path)
            self.sync("预览显示保存版 / Preview shows the saved revision")
        except Exception as exc:
            if self.node is None:
                raise
            self.error(exc)

    def sync(self, message, findings=None):
        self.base = self.design.version
        self.nodes = self.design.nodes()
        self.trial_nodes = None
        options = [f"{n['board']}  /  {n['id']}   ·   {n['type']}" for n in self.nodes]
        self.selector.config(values=options)
        previous = self.node and self.node["id"]
        default = next((i for i, n in enumerate(self.nodes) if not n.get("locked")), 0)
        index = next((i for i, n in enumerate(self.nodes) if n["id"] == previous), default)
        self.saved_proof = self.proof = self.node = None
        self.status.config(text=message)
        self.saved_findings = self.design.check() if findings is None else findings
        self.report(self.saved_findings)
        if self.nodes:
            self.selector.current(index)
            self.select()
        else:
            self.selector.set("")
            self.clear_form()
            self.save_button.state(["disabled"])
            self.preview_button.state(["disabled"])
            self.show_board(None)

    def report(self, findings, changed=()):
        trial = self.trial_nodes is not None
        title = "试改 · 未保存  Draft" if trial else "保存版  Saved"
        self.revision.config(text=f"{title}  ·  {self.base[:12]}")
        self.preview_button.config(text="返回保存版  Back" if trial else "试改  Preview")
        self.summary.config(text=f"预检  Preflight  ·  {len(findings)}")
        self.findings = findings
        self.issues.delete(0, "end")
        self.targets = []
        for issue in findings:
            line = "   ".join(str(issue[k]) for k in ("code", "id", "other") if k in issue)
            self.issues.insert("end", line)
            self.targets.append(issue.get("id"))
        for key in changed:
            self.issues.insert("end", f"改动  Changed   {key}")
            self.targets.append(key)

    def jump_to_issue(self, event):
        selected = self.issues.curselection()
        if selected:
            target = self.targets[selected[0]]
            for i, node in enumerate(self.nodes):
                if node["id"] == target:
                    self.selector.current(i)
                    self.select()
                    break

    def clear_form(self):
        for child in self.inspector.winfo_children():
            child.destroy()
        self.entries, self.content, self.photo = {}, None, None

    def select(self, event=None):
        import tkinter as tk
        from tkinter import ttk

        index = self.selector.current()
        if index < 0 or self.nodes[index] is self.node:
            return
        if not self.can_leave():
            self.selector.current(self.nodes.index(self.node))
            return
        if self.node is not None:
            self.restore_preview()
            self.status.config(text="预览显示保存版 / Preview shows the saved revision")
        previous = self.node and self.node["board"]
        self.node = self.nodes[index]
        self.clear_form()
        locked = self.node.get("locked", False)
        for button in (self.save_button, self.preview_button):
            button.state(["disabled" if locked else "!disabled"])
        panel = self.inspector
        if locked or self.node.get("pin"):
            note = "已锁定 / Locked" if locked else "按锚点偏移或网格定位 / Offsets or grid"
            ttk.Label(panel, text=note).pack(anchor="w")
        if self.node["type"] == "path":
            ttk.Label(panel, text="宽高只改变裁切框 / W and H crop the path").pack(anchor="w")
        geometry = ttk.Frame(panel)
        geometry.pack(fill="x")
        for key, value in fields(self.node).items():
            if key == "text":
                ttk.Label(panel, text="文字 Text").pack(anchor="w", pady=(5, 0))
                self.content = tk.Text(panel, width=36, height=4, wrap="char", undo=True)
                self.content.insert("1.0", value)
                self.content.pack(fill="x")
                if locked:
                    self.content.config(state="disabled")
                else:
                    self.content.edit_modified(False)
                    self.content.bind("<<Modified>>", self.text_changed)
                continue
            if key in _BOX or key in _PIN:
                col = ttk.Frame(geometry)
                col.pack(side="left", expand=True, fill="x")
                ttk.Label(col, text=_PIN.get(key, key.upper())).pack(anchor="w")
                entry = ttk.Entry(col, width=6)
                entry.pack(fill="x", padx=(0, 3))
            else:
                row = ttk.Frame(panel)
                row.pack(fill="x", pady=(6, 0))
                caption = {"fill": "颜色 Fill", "font": "字体 Font", "size": "字号 Size"}[key]
                ttk.Label(row, text=caption, width=12).pack(side="left")
                if key == "fill" and not locked:
                    ttk.Button(row, text="…", width=3, command=self.pick_color).pack(side="right")
                if key == "font" and not locked:
                    entry = ttk.Combobox(row, width=18, postcommand=self.list_fonts)
                else:
                    entry = ttk.Entry(row)
                entry.pack(fill="x", expand=True)
            entry.insert(0, value)
            if locked:
                entry.state(["readonly"])
            else:
                # The widget owns the variable and its trace until the form is replaced.
                entry.value = tk.StringVar(entry, value)
                entry.configure(textvariable=entry.value)
                entry.value.trace_add("write", self.edited)
            self.entries[key] = entry
        if self.node["type"] == "image" and not locked:
            ttk.Button(panel, text="更换图片  Replace image…", command=self.choose).pack(
                fill="x", pady=6
            )
            self.filename = ttk.Label(panel, text="", wraplength=300)
            self.filename.pack(anchor="w")
        if previous != self.node["board"]:
            self.show_board(self.node["board"])
        else:
            self.highlight()

    def list_fonts(self):
        from .render import fonts

        self.entries["font"].configure(values=fonts())

    def pick_color(self):
        from tkinter import colorchooser

        field = self.entries["fill"]
        color = colorchooser.askcolor(parent=self.root, title="选择颜色 / Pick color")[1]
        if color:
            field.delete(0, "end")
            field.insert(0, color.upper())

    def choose(self):
        from tkinter import filedialog

        path = filedialog.askopenfilename(parent=self.root, title="选择图片 / Choose image")
        if path:
            self.photo = Path(path)
            self.filename.config(text=self.photo.name)
            self.edited()

    def text_changed(self, event):
        if event.widget is self.content and self.content.edit_modified():
            self.content.edit_modified(False)
            self.edited()

    def edited(self, *_):
        self.restore_preview()
        self.status.config(text="输入未保存 · 画面为保存版 / Unsaved edits · Showing saved version")

    def restore_preview(self):
        if self.trial_nodes is not None:
            self.trial_nodes = None
            self.report(self.saved_findings)
            self.display(self.saved_proof)

    def toggle_preview(self):
        if self.trial_nodes is not None:
            self.edited()
            return
        if not self.dirty():
            self.status.config(text="没有修改 / No changes")
            return
        try:
            if self.content is not None:
                self.content.edit_modified(False)
            candidate = self.design.draft()
            result = submit(candidate, self.base, self.node, self.values(), self.photo)
            if result is None or not result["changed"]:
                self.status.config(text="没有可见改动 / No visible changes")
                return
            proof = candidate.preview(self.node["board"], max_side=1280)
            # Keep only the proof and hit boxes. Save always checks the original session.
            self.trial_nodes = candidate.nodes()
            self.report(result["issues"], result["changed"])
            keys = result["changed"]
            summary = ", ".join(keys[:3]) + (" …" if len(keys) > 3 else "")
            self.status.config(text=f"未保存  Draft  ·  改动  Changed ({len(keys)})  {summary}")
            self.display(proof)
        except _EDIT_ERRORS as exc:
            self.error(exc)

    def show_board(self, board):
        self.saved_proof = self.design.preview(board, max_side=1280)
        self.display(self.saved_proof)

    def display(self, proof):
        self.viewport = None
        self.proof = proof
        self.canvas.delete("all")
        self.resize()

    def pick_object(self, event):
        if self.node is None or self.viewport is None:
            return
        left, top, sx, sy = self.viewport
        x, y = (event.x - left) / sx, (event.y - top) / sy
        board = self.node["board"]
        width, height = self.design.board_size(board)
        if not (0 <= x < width and 0 <= y < height):
            return
        # Form edits preserve object order but may move dependent frames.
        objects = self.trial_nodes or self.nodes
        for i in reversed(range(len(objects))):
            node = objects[i]
            a, b, w, h = node["box"]
            if node["board"] == board and a <= x < a + w and b <= y < b + h:
                self.selector.current(i)
                self.select()
                break

    def highlight(self):
        self.canvas.delete("selection")
        if self.node is None or self.viewport is None:
            return
        left, top, sx, sy = self.viewport
        active = self.trial_nodes[self.selector.current()] if self.trial_nodes else self.node
        x, y, w, h = active["box"]
        box = (left + x * sx, top + y * sy, left + (x + w) * sx, top + (y + h) * sy)
        self.canvas.create_rectangle(*box, tags="selection", outline="white", width=2)
        self.canvas.create_rectangle(
            *box, tags="selection", outline="#135ED3", dash=(5, 3), width=2
        )

    def resize(self, event=None):
        if self.preview_job is not None:
            self.root.after_cancel(self.preview_job)
        self.preview_job = self.root.after(60, self.draw)

    def draw(self):
        from PIL import Image, ImageTk

        self.preview_job = None
        if self.proof is None:
            return
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        image = self.proof.copy()
        image.thumbnail((max(width - 28, 1), max(height - 28, 1)), Image.Resampling.LANCZOS)
        self.picture = ImageTk.PhotoImage(image, master=self.root)
        self.canvas.delete("all")
        x, y = (width - image.width) // 2, (height - image.height) // 2
        self.canvas.create_image(x, y, anchor="nw", image=self.picture)
        if self.node is not None:
            w, h = self.design.board_size(self.node["board"])
            self.viewport = (x, y, image.width / w, image.height / h)
            self.highlight()

    def save(self, event=None):
        if self.node is None or self.node.get("locked"):
            return
        try:
            result = submit(self.design, self.base, self.node, self.values(), self.photo)
            if result is None:
                self.status.config(text="没有修改 / No changes")
            else:
                self.sync("已保存  Saved   ·   " + ", ".join(result["changed"]), result["issues"])
        except _EDIT_ERRORS as exc:
            self.error(exc)

    def navigate(self, action):
        if self.can_leave():
            try:
                operation = self.design.undo if action == "undo" else self.design.redo
                operation(base=self.base)
                self.sync("已撤销 / Undone" if action == "undo" else "已重做 / Redone")
            except _EDIT_ERRORS as exc:
                self.error(exc)


def run(path):
    """Launch only on explicit request, with no desktop dependency in batch mode."""
    try:
        import tkinter as tk
    except ImportError as exc:
        raise RuntimeError("请安装 Tk / Install Python with Tk, or use pm-design patch") from exc
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        raise RuntimeError("需要图形桌面 / A desktop is required. Use pm-design patch") from exc
    try:
        Editor(root, path)
    except Exception:
        root.destroy()
        raise
    root.mainloop()
