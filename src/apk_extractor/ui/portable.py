"""Portable Windows front end for machines without Qt or a Python installation."""
from pathlib import Path
import sys
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from .controller import Controller, TITLE, OPTIONS, COLORS, GUIDE, open_folder
from ..models import validate, UserError


def dark_mode():
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
                return not winreg.QueryValueEx(key, "AppsUseLightTheme")[0]
        except OSError:
            pass
    return False


class Window:
    def __init__(self, root, settings=None):
        self.root = root
        self.c = Controller(self, settings)
        root.title(TITLE)
        root.protocol("WM_DELETE_WINDOW", self.c.close)
        icon = Path(__file__).resolve().parents[1] / "rea.ico"
        if icon.exists() and sys.platform == "win32":
            root.iconbitmap(default=str(icon))
        self.dark = dark_mode()
        self.bg, self.panel, self.fg, self.muted, self.line, self.blue = (
            ("#131922", "#1d2634", "#f4f7ff", "#abbad0", "#394555", "#80b4ff") if self.dark else
            ("#f2f5f9", "#ffffff", "#142239", "#51627b", "#d9e0e9", "#175dcc"))
        root.configure(bg=self.bg)
        self.font = "Segoe UI"
        root.option_add("*Font", (self.font, 10))
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", font=(self.font, 10), background=self.panel, foreground=self.fg,
                        bordercolor=self.line, lightcolor=self.line, darkcolor=self.line)
        style.configure("TEntry", fieldbackground=self.panel, insertcolor=self.fg, padding=8)
        style.configure("TCombobox", fieldbackground=self.panel, padding=6, arrowcolor=self.fg)
        style.map("TCombobox", fieldbackground=[("readonly", self.panel)], foreground=[("readonly", self.fg)])
        style.configure("TCheckbutton", padding=(0, 3), indicatorbackground=self.bg)
        style.map("TCheckbutton", background=[("active", self.panel)], indicatorbackground=[("selected", "#6fafff")])
        style.configure("Horizontal.TProgressbar", troughcolor=self.line, background="#2868de",
                        borderwidth=0, thickness=6, lightcolor="#2868de", darkcolor="#2868de")
        self.pkg = tk.StringVar()
        self.folder = tk.StringVar(value=self.c.cfg["folder"])
        self.opts = {k: tk.BooleanVar(value=self.c.cfg.get(k, default)) for k, _, default in OPTIONS}
        self.shell = tk.Frame(root, bg=self.bg, padx=22, pady=17)
        self.shell.pack(fill="both", expand=True)
        top = self.row(self.shell)
        self.label(top, "REA", 18, bold=True).pack(side="left")
        self.label(top, "APK & IL2CPP Extractor", 11, self.muted).pack(side="left", padx=12)
        self.button(top, "Settings", self.settings_dialog, flat=True).pack(side="right")
        self.button(top, "History", self.history, flat=True).pack(side="right", padx=6)
        self.status = self.row(self.shell, 6)
        self.dot = self.label(self.status, "●", 11, COLORS["amber"])
        self.dot.pack(side="left")
        self.state = self.label(self.status, "Checking ADB…", 10, self.muted)
        self.state.pack(side="left", padx=5)
        for widget in (self.state, self.dot):
            widget.configure(cursor="hand2")
            widget.bind("<Button-1>", lambda _: self.settings_dialog())
        self.label(self.status, "USB ONLY", 8, self.muted, True).pack(side="right")
        self.card = tk.Frame(self.shell, bg=self.panel, highlightthickness=1, highlightbackground=self.line, padx=18, pady=12)
        self.card.pack(fill="x", pady=(4, 14))
        self.device = ttk.Combobox(self.card, state="readonly")
        self.device.bind("<<ComboboxSelected>>", self.device_selected)
        self.first = self.row(self.card, 3)
        self.label(self.first, "Package ID", bold=True).pack(side="left")
        self.detect = self.button(self.first, "Detect open app", lambda: self.c.pick(True), flat=True)
        self.detect.pack(side="right")
        a = self.row(self.card)
        self.pick = self.button(a, "Pick app…", self.c.pick)
        self.pick.pack(side="right", padx=(10, 0))
        self.package_input = ttk.Entry(a, textvariable=self.pkg)
        self.package_input.pack(side="left", fill="x", expand=True)
        self.label(self.card, "Output folder", bold=True).pack(anchor="w", pady=(15, 6))
        b = self.row(self.card)
        self.browse = self.button(b, "Browse…", self.choose_folder)
        self.browse.pack(side="right", padx=(10, 0))
        self.folder_input = ttk.Entry(b, textvariable=self.folder)
        self.folder_input.pack(side="left", fill="x", expand=True)
        self.preview = self.label(self.card, "", 9, self.muted)
        self.preview.pack(anchor="w", pady=(7, 10))
        self.pkg.trace_add("write", self.update_preview)
        self.folder.trace_add("write", self.update_preview)
        self.update_preview()
        tk.Frame(self.card, bg=self.line, height=1).pack(fill="x")
        opt = self.row(self.card, 6)
        self.disclosure = self.button(opt, "▸  Export options", self.toggle, flat=True)
        self.disclosure.pack(side="left")
        self.summary = self.label(opt, "", 9, self.muted)
        self.summary.pack(side="right")
        self.more = tk.Frame(self.card, bg=self.panel)
        self.inputs = [self.package_input, self.folder_input, self.browse, self.pick, self.detect]
        for k, label, _ in OPTIONS:
            widget = ttk.Checkbutton(self.more, text=label, variable=self.opts[k], command=self.summarize)
            widget.pack(anchor="w")
            self.inputs.append(widget)
        self.summarize()
        attach = self.row(self.more, 4)
        self.attach = self.button(attach, "Attach symbols or mapping…", self.choose_files)
        self.attach.pack(side="left")
        self.inputs.append(self.attach)
        self.clear = self.button(attach, "Clear", lambda: self.files(()), flat=True)
        self.clear.pack(side="right")
        self.inputs.append(self.clear)
        self.count = self.label(attach, "0 files", 9, self.muted)
        self.count.pack(side="right", padx=6)
        self.action = self.button(self.shell, "Extract package", self.c.start, primary=True)
        self.action.pack(fill="x")
        self.bar = ttk.Progressbar(self.shell, maximum=100)
        self.bar.pack(fill="x", pady=(13, 7))
        bottom = self.row(self.shell)
        self.button(bottom, "Activity log", self.show_log, flat=True).pack(side="right")
        self.message = self.label(bottom, "Ready to export", 9, self.muted)
        self.message.pack(side="left")
        self.logs = []
        self.last_state = None
        self.serials = []
        root.minsize(635, 440)
        root.after(30, self.pump)

    def row(self, parent, pad=0):
        row = tk.Frame(parent, bg=parent["bg"])
        row.pack(fill="x", pady=pad)
        return row

    def label(self, parent, text, size=10, color=None, bold=False):
        return tk.Label(parent, text=text, font=(self.font, size, "bold" if bold else "normal"),
                        bg=parent["bg"], fg=color or self.fg, anchor="w", justify="left", bd=0)

    def button(self, parent, text, command, flat=False, primary=False):
        bg = "#205fd2" if primary else parent["bg"] if flat else self.bg
        fg = "#ffffff" if primary else self.blue if flat else self.fg
        return tk.Button(parent, text=text, command=command, relief="flat", bd=0, cursor="hand2",
                         padx=5 if flat else 15, pady=10 if primary else 3 if flat else 7, bg=bg, fg=fg,
                         activebackground="#16459b" if primary else self.line, activeforeground=fg,
                         font=(self.font, 11 if primary else 10, "bold" if primary else "normal"))

    def summarize(self):
        text = ["All APKs" if self.opts["apks"].get() else "No APKs"]
        text.append("Masked serial" if self.opts["mask"].get() else "Full serial")
        self.summary.config(text="  ·  ".join(text))

    def toggle(self):
        if self.more.winfo_manager():
            self.more.pack_forget()
            self.disclosure.config(text="▸  Export options")
        else:
            self.more.pack(fill="x")
            self.disclosure.config(text="▾  Export options")
        self.resize()

    def resize(self):
        self.root.update_idletasks()
        width = max(635, self.root.winfo_reqwidth(), self.root.winfo_width())
        self.root.geometry(f"{width}x{max(440, self.root.winfo_reqheight())}")

    def update_preview(self, *_):
        package, folder, _ = self.values()
        text, color = "Enter a package ID or choose an installed app.", self.muted
        if package:
            try:
                validate(package)
                path = str(Path(folder) / (package + ".zip"))
                text = "Will create  " + (path if len(path) < 75 else "…" + path[-72:])
            except UserError:
                text, color = "Use a package ID such as com.example.game", "#df7240"
        self.preview.config(text=text, fg=color)

    def values(self):
        return self.pkg.get().strip(), self.folder.get().strip(), {k: v.get() for k, v in self.opts.items()}

    def choose_folder(self):
        path = filedialog.askdirectory(parent=self.root, initialdir=self.folder.get(), mustexist=True)
        if path:
            self.folder.set(str(Path(path)))
            self.c.remember()

    def choose_files(self):
        paths = filedialog.askopenfilenames(parent=self.root, title="Select local symbols or mapping",
                                             filetypes=[("Symbols and mapping", "*.zip *.txt *.so")])
        if paths:
            self.files(paths)

    def files(self, items):
        self.c.attachments = tuple(map(Path, items))
        self.count.config(text=f"{len(items)} files")

    def worker(self, fn):
        threading.Thread(target=fn, daemon=True).start()

    def pump(self):
        self.c.tick()
        if self.root.winfo_exists():
            self.root.after(70, self.pump)

    def device_selected(self, _):
        i = self.device.current()
        self.c.select(self.serials[i] if i >= 0 else "")

    def connection(self, color, text, devices, current):
        state = (color, text, tuple(devices), self.c.selected)
        if self.last_state == state:
            return
        self.last_state = state
        self.dot.config(fg=COLORS[color])
        self.state.config(text=text[:65])
        self.log(text)
        self.serials = [d.serial for d in devices]
        if len(devices) > 1:
            self.device.configure(values=[d.display for d in devices])
            self.device.pack(before=self.first, fill="x", pady=6)
            if self.c.selected in self.serials:
                self.device.current(self.serials.index(self.c.selected))
            else:
                self.device.set("Select a device")
        else:
            self.device.pack_forget()
        self.resize()

    def picker_busy(self, busy):
        for button in [self.pick, self.detect]:
            button.config(state="disabled" if busy else "normal")

    def running(self, active):
        for widget in self.inputs:
            widget.configure(state="disabled" if active else "normal")
        self.device.configure(state="disabled" if active else "readonly")
        self.action.config(text="Cancel export" if active else "Extract package",
                           command=self.c.cancel if active else self.c.start)

    def progress(self, percent, text):
        self.bar["value"] = percent
        self.message.config(text=text if len(text) <= 58 else text[:55] + "…")
        self.log(text)

    def log(self, text):
        self.logs = (self.logs + [text])[-250:]

    def dialog(self, title):
        win = tk.Toplevel(self.root, padx=20, pady=18, bg=self.panel)
        win.title("REA")
        win.transient(self.root)
        win.geometry(f"+{self.root.winfo_x() + 35}+{self.root.winfo_y() + 55}")
        self.label(win, title, 13, bold=True).pack(anchor="w", pady=(0, 10))
        win.bind("<Escape>", lambda _: win.destroy())
        win.grab_set()
        return win

    def text_box(self, parent, text, height=12):
        box = tk.Text(parent, bg=self.bg, fg=self.fg, wrap="word", width=68, height=height,
                      bd=0, padx=8, pady=6, font=("Consolas", 9))
        box.insert("1.0", text)
        box.config(state="disabled")
        box.pack(fill="both", expand=True, pady=6)
        return box

    def show_log(self):
        self.text_box(self.dialog("Activity log"), "\n".join(self.logs)).see("end")

    def history(self):
        win = self.dialog("Recent exports")
        box = self.text_box(win, "\n\n".join(f"{t}   •   {state}\n{pkg}   ({v})"
                                           for t, pkg, v, state in self.c.cfg["history"]) or "No exports yet.")
        def clear():
            self.c.cfg["history"] = []
            self.c.save()
            win.destroy()
        self.button(win, "Clear history", clear).pack(anchor="e")

    def settings_dialog(self):
        win = self.dialog("USB connection")
        guide = self.label(win, GUIDE, color=self.muted)
        guide.configure(wraplength=470)
        guide.pack(anchor="w")
        self.text_box(win, self.c.adb.path or "ADB not found", 3)
        row = self.row(win, 4)

        def locate():
            file = filedialog.askopenfilename(parent=win, title="Locate ADB", filetypes=[("ADB", "adb.exe adb")])
            if file:
                self.c.change_adb(file)
                win.destroy()
        self.button(row, "Locate ADB…", locate, primary=True).pack(side="left")
        self.button(row, "Auto-detect", lambda: (self.c.change_adb(""), win.destroy())).pack(side="right")

    def set_package(self, value):
        self.pkg.set(value)

    def picker(self, packages):
        win = self.dialog("Select an installed app")
        query = tk.StringVar()
        field = ttk.Entry(win, textvariable=query)
        field.pack(fill="x")
        field.focus_set()
        box = tk.Listbox(win, width=58, height=13, bg=self.bg, fg=self.fg, relief="flat",
                         selectbackground="#205fd2", highlightthickness=0)
        box.pack(fill="both", expand=True, pady=10)

        def refresh(*_):
            box.delete(0, "end")
            for name in packages:
                if query.get().lower() in name.lower():
                    box.insert("end", name)
            box.selection_set(0)

        def select(*_):
            if box.curselection():
                self.set_package(box.get(box.curselection()[0]))
                win.destroy()
        refresh()
        query.trace_add("write", refresh)
        box.bind("<Double-1>", select)
        win.bind("<Return>", select)
        row = self.row(win)
        self.button(row, "Detect open app", lambda: (win.destroy(), self.c.pick(True)), flat=True).pack(side="left")
        self.button(row, "Select", select, primary=True).pack(side="right")

    def collision(self):
        win = self.dialog("Archive already exists")
        self.label(win, "Choose how to save this export.").pack(anchor="w")
        result = ["cancel"]
        row = self.row(win, 10)
        for value, name in [("cancel", "Cancel"), ("overwrite", "Overwrite"), ("timestamp", "Add timestamp")]:
            self.button(row, name, lambda v=value: (result.append(v), win.destroy()),
                        primary=value == "timestamp").pack(side="left", padx=4)
        win.wait_window()
        return result[-1]

    def confirm(self, text):
        return messagebox.askokcancel("REA", text, parent=self.root)

    def error(self, error):
        win = self.dialog(error.title)
        self.label(win, str(error)).pack(anchor="w")
        if error.details:
            self.button(win, "Technical details", lambda: self.text_box(win, error.details, 5), flat=True).pack(anchor="w")
        if error.title == "Package not found":
            self.button(win, "Pick app…", lambda: (win.destroy(), self.c.pick())).pack(anchor="w")
        self.button(win, "Close", win.destroy).pack(anchor="e", pady=6)

    def success(self, target, report):
        win = self.dialog("Export saved" if not report["warnings"] else "Export saved with warnings")
        self.text_box(win, str(target) + "\n\n" + "\n".join(report["warnings"]), 6)
        row = self.row(win)
        self.button(row, "Close", win.destroy).pack(side="left")
        self.button(row, "Open output folder", lambda: (open_folder(target.parent), win.destroy()), primary=True).pack(side="right")

    def quit(self):
        self.root.quit()


def launch():
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    root = tk.Tk()
    if "--self-test" in sys.argv:
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as directory:
            root.withdraw()
            win = Window(root, Path(directory) / "prefs.json")
            win.c.polling = True
            win.set_package("com.example.test")
            win.toggle()
            win.running(True)
            win.running(False)
            root.update()
            win.c.remember()
            if not win.c.path.is_file():
                raise RuntimeError("Failed to save test preferences")
            root.destroy()
            return
    Window(root)
    root.mainloop()
    root.destroy()
