"""Linux drawing and window-management backend for the compiled Mapanare shell."""

import ctypes as ct
import os
import subprocess
import tkinter as tk
from pathlib import Path

HERE = Path(__file__).resolve().parent
lib = ct.CDLL(str(HERE / "libvela-desktop.so"))
integer = ct.c_int64
Element = ct.CFUNCTYPE(integer, *([integer] * 8), ct.c_void_p, integer)
Sail = ct.CFUNCTYPE(integer, *([integer] * 7))
Editor = ct.CFUNCTYPE(integer, *([integer] * 7))
Surface = ct.CFUNCTYPE(integer, *([integer] * 5))
Register = ct.CFUNCTYPE(integer, integer, ct.c_void_p, integer, ct.c_void_p, integer)
lib.vela_bind.argtypes = [Element, Sail, Editor, Surface, Register]
lib.vela_bind.restype = None
for routine, args in (
    ("vela_start", []),
    ("vela_action", [integer]),
    ("vela_draw", [integer, integer]),
):
    fn = getattr(lib, routine)
    fn.argtypes, fn.restype = args, integer


def color(value):
    return f"#{value:06x}"


def wm(*args):
    return subprocess.run(["wmctrl", *args], capture_output=True, text=True, check=False)


class Session:
    def __init__(self):
        self.root = tk.Tk(className="Vela")
        self.root.title("Vela")
        self.root.attributes("-type", "desktop")
        self.canvas = tk.Canvas(self.root, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.controls = {}
        self.documents = {}
        self.targets = {}
        self.applied = {}
        self.processes = {}
        self.programs = {}
        self.failed = {}
        self.redraw = None
        self.callbacks = (
            Element(self.element),
            Sail(self.sail),
            Editor(self.editor),
            Surface(self.surface),
            Register(self.register_app),
        )
        lib.vela_bind(*self.callbacks)
        lib.vela_start()
        lib.vela_action(11)
        self.root.geometry(f"{self.root.winfo_screenwidth()}x{self.root.winfo_screenheight()}+0+0")
        self.canvas.bind("<Configure>", self.resize)
        self.root.after(200, self.sync_windows)

    def resize(self, _event):
        if self.redraw:
            self.root.after_cancel(self.redraw)
        self.redraw = self.root.after_idle(self.draw)

    def action(self, action_id):
        lib.vela_action(action_id)
        self.draw()
        # Retry a failed app when the user explicitly selects it or the tiled workflow.
        if action_id == 11 or action_id in self.programs:
            for app in self.targets:
                if action_id == 11 or app == action_id:
                    self.failed.pop(app, None)
        self.sync_windows(schedule=False)

    def draw(self):
        self.redraw = None
        self.canvas.delete("all")
        for widget in (*self.controls.values(), *self.documents.values()):
            widget.place_forget()
        self.targets = {}
        lib.vela_draw(self.canvas.winfo_width(), self.canvas.winfo_height())
        for app, reason in self.failed.items():
            if app in self.targets:
                x, y, _, _ = self.targets[app]
                self.canvas.create_text(x + 14, y + 18, anchor="nw", fill="white", text=reason)

    def element(self, action, x, y, w, h, bg, ink, size, data, length):
        label = ct.string_at(data, length).decode("utf-8")
        if action:
            if action not in self.controls:
                self.controls[action] = tk.Button(
                    self.canvas,
                    command=lambda: self.action(action),
                    bd=0,
                    relief="flat",
                    highlightthickness=0,
                )
            button = self.controls[action]
            button.configure(
                text=label,
                fg=color(ink),
                bg=color(bg),
                font=("sans", -size),
                activeforeground=color(ink),
                activebackground=color(bg),
            )
            button.place(x=x, y=y, width=w, height=h)
            button.lift()
        else:
            if bg >= 0:
                self.canvas.create_rectangle(x, y, x + w, y + h, fill=color(bg), outline="")
            if label:
                self.canvas.create_text(
                    x + 12,
                    y + h // 2,
                    anchor="w",
                    text=label,
                    fill=color(ink),
                    font=("sans", -size),
                )
        return 0

    def sail(self, ax, ay, bx, by, cx, cy, shade):
        self.canvas.create_polygon(ax, ay, bx, by, cx, cy, fill=color(shade), outline="")
        return 0

    def editor(self, doc, x, y, w, h, bg, ink):
        if doc not in self.documents:
            self.documents[doc] = tk.Text(self.canvas, bd=0, padx=10, pady=8, wrap="word")
        entry = self.documents[doc]
        entry.configure(bg=color(bg), fg=color(ink), insertbackground=color(ink))
        entry.place(x=x, y=y, width=w, height=h)
        for button in self.controls.values():
            button.lift()
        return 0

    def register_app(self, app, binary, binary_len, wm_class, class_len):
        self.programs[app] = (
            ct.string_at(binary, binary_len).decode(),
            ct.string_at(wm_class, class_len).decode().lower(),
        )
        return 0

    def surface(self, app, x, y, w, h):
        if app in self.programs and w > 0 and h > 0:
            self.targets[app] = (x, y, w, h)
        return 0

    def sync_windows(self, schedule=True):
        # Openbox supplies ICCCM/EWMH management. Only registered apps'
        # main windows are moved. Dialogs retain their transient placement.
        windows = wm("-lx").stdout.splitlines()
        for app, (binary, wm_class) in self.programs.items():
            ids = [
                fields[0]
                for line in windows
                if len(fields := line.split(None, 4)) >= 4
                and fields[2].lower().endswith("." + wm_class)
            ]
            target = self.targets.get(app)
            process = self.processes.get(app)
            if not ids and process is not None and process.poll() is not None:
                self.processes.pop(app)
                self.applied.pop(app, None)
                self.failed[app] = f"{binary} closed. Use Applications to reopen it."
                self.draw()
            if target and not ids and app not in self.failed and app not in self.processes:
                try:
                    self.processes[app] = subprocess.Popen([binary], cwd=Path.home())
                except OSError as exc:
                    self.failed[app] = str(exc)
                    self.draw()
            if ids and self.applied.get(app) != (ids[0], target):
                wid = ids[0]
                if target is None:
                    wm("-ir", wid, "-t", "1")
                else:
                    wm("-ir", wid, "-t", "0")
                    wm("-ir", wid, "-b", "remove,maximized_vert,maximized_horz")
                    wm("-ir", wid, "-e", "0," + ",".join(map(str, target)))
                self.applied[app] = (wid, target)
            if not ids:
                self.applied.pop(app, None)
        if schedule:
            self.root.after(350, self.sync_windows)


if __name__ == "__main__":
    os.environ.setdefault("GDK_BACKEND", "x11")
    Session().root.mainloop()
