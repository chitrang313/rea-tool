"""Native PySide6 edition for Windows and macOS."""
from pathlib import Path
import sys

from PySide6 import QtWidgets as W
from PySide6.QtCore import QTimer, QThreadPool, QRunnable, Qt, QUrl
from PySide6.QtGui import QIcon, QDesktopServices

from .controller import Controller, TITLE, OPTIONS, COLORS, GUIDE
from ..models import validate, UserError


class Worker(QRunnable):
    def __init__(self, task):
        super().__init__()
        self.task = task

    def run(self):
        self.task()


class Window(W.QWidget):
    def __init__(self, settings=None):
        super().__init__()
        self.c = Controller(self, settings)
        self.setWindowTitle(TITLE)
        self.setWindowIcon(QIcon(str(Path(__file__).resolve().parents[1] / "rea.ico")))
        self.setMinimumWidth(625)
        self.setStyleSheet("""
            QWidget {font-size: 14px}
            QLabel#title {font-weight: 700; font-size: 21px}
            QLineEdit,QComboBox {padding: 8px; border: 1px solid palette(mid); border-radius: 6px}
            QPushButton {padding: 7px 12px}
            QPushButton#go {background: #205fd2; color: white; font-weight: bold; padding: 13px; border-radius: 7px}
            QPushButton#go:hover {background: #174eb4}
            QProgressBar {height: 6px; border-radius: 3px; background: palette(midlight)}
            QProgressBar::chunk {background: #2868de; border-radius: 3px}
        """)
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(10)
        title = W.QLabel("REA   ·   APK & IL2CPP Extractor")
        title.setObjectName("title")
        self.row(layout, title, None, self.btn("History", self.history), self.btn("Settings", self.settings_dialog))
        self.dot = W.QLabel("●")
        self.state = self.btn("Checking ADB…", self.settings_dialog)
        self.state.setFlat(True)
        self.row(layout, self.dot, self.state, None, W.QLabel("USB ONLY"))
        self.device = W.QComboBox()
        self.device.hide()
        layout.addWidget(self.device)
        self.device.activated.connect(lambda _: self.c.select(self.device.currentData() or ""))
        self.detect = self.btn("Detect open app", lambda: self.c.pick(True))
        self.detect.setFlat(True)
        self.row(layout, W.QLabel("<b>Package ID</b>"), None, self.detect)
        self.pkg = W.QLineEdit()
        self.pkg.setPlaceholderText("com.example.game")
        self.pick = self.btn("Pick app…", lambda: self.c.pick())
        self.row(layout, self.pkg, self.pick)
        layout.addWidget(W.QLabel("<b>Output folder</b>"))
        self.folder = W.QLineEdit(self.c.cfg["folder"])
        self.browse = self.btn("Browse…", self.choose_folder)
        self.row(layout, self.folder, self.browse)
        self.preview = W.QLabel()
        self.preview.setTextFormat(Qt.TextFormat.PlainText)
        self.pkg.textChanged.connect(self.preview_path)
        self.folder.textChanged.connect(self.preview_path)
        layout.addWidget(self.preview)
        self.toggle = self.btn("▸  Export options", self.expand)
        self.toggle.setFlat(True)
        self.summary = W.QLabel()
        self.row(layout, self.toggle, None, self.summary)
        self.more = W.QWidget()
        inner = W.QVBoxLayout(self.more)
        self.opts = {}
        for key, label, default in OPTIONS:
            opt = W.QCheckBox(label)
            opt.setChecked(self.c.cfg.get(key, default))
            self.opts[key] = opt
            inner.addWidget(opt)
            opt.toggled.connect(self.summarize)
        self.preview_path()
        self.summarize()
        self.count = W.QLabel("0 files")
        self.row(inner, self.btn("Attach symbols or mapping…", self.attach), None, self.count,
                 self.btn("Clear", lambda: self.files([])))
        self.more.hide()
        layout.addWidget(self.more)
        self.action = self.btn("Extract package", lambda: self.c.cancel() if self.c.busy else self.c.start())
        self.action.setObjectName("go")
        layout.addWidget(self.action)
        self.bar = W.QProgressBar()
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        layout.addWidget(self.bar)
        self.message = W.QLabel("Ready to export")
        self.row(layout, self.message, None, self.btn("Activity log", lambda: self.show_log("Activity log", self.logs)))
        self.inputs = [self.pkg, self.folder, self.device, self.more, self.browse, self.pick, self.detect]
        self.logs = []
        self.previous = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.c.tick)
        self.timer.start(70)

    @staticmethod
    def row(layout, *widgets):
        h = W.QHBoxLayout()
        for widget in widgets:
            if widget is None:
                h.addStretch()
            else:
                h.addWidget(widget)
        layout.addLayout(h)

    @staticmethod
    def btn(label, func):
        b = W.QPushButton(label)
        b.clicked.connect(lambda: func())
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        return b

    def worker(self, fn):
        QThreadPool.globalInstance().start(Worker(fn))

    def summarize(self):
        self.summary.setText(("All APKs" if self.opts["apks"].isChecked() else "No APKs") +
                             ("   ·   Masked serial" if self.opts["mask"].isChecked() else "   ·   Full serial"))

    def values(self):
        return self.pkg.text().strip(), self.folder.text().strip(), {k: v.isChecked() for k, v in self.opts.items()}

    def preview_path(self):
        pkg, folder, _ = self.values()
        try:
            validate(pkg)
            path = str(Path(folder) / (pkg + ".zip"))
            self.preview.setText("Will create  " + self.preview.fontMetrics().elidedText(path, Qt.TextElideMode.ElideMiddle, 460))
        except UserError:
            self.preview.setText("Choose an installed app or enter a valid package ID.")

    def choose_folder(self):
        folder = W.QFileDialog.getExistingDirectory(self, "Choose output folder", self.folder.text())
        if folder:
            self.folder.setText(folder)
            self.c.remember()

    def expand(self):
        self.more.setVisible(self.more.isHidden())
        self.toggle.setText(("▸" if self.more.isHidden() else "▾") + "  Export options")
        QTimer.singleShot(0, self.adjustSize)

    def attach(self):
        files, _ = W.QFileDialog.getOpenFileNames(self, "Select attachments", "", "Symbols and mapping (*.zip *.so *.txt)")
        if files:
            self.files(files)

    def files(self, paths):
        self.c.attachments = tuple(map(Path, paths))
        self.count.setText(f"{len(paths)} files")

    def connection(self, color, text, devices, current):
        state = (color, text, tuple(devices), self.c.selected)
        if state == self.previous:
            return
        self.previous = state
        self.log(text)
        self.dot.setStyleSheet("color: " + COLORS[color])
        self.state.setText(text)
        self.device.clear()
        self.device.addItem("Select a device", "")
        for d in devices:
            self.device.addItem(d.display, d.serial)
        self.device.setCurrentIndex(max(0, self.device.findData(self.c.selected)))
        self.device.setVisible(len(devices) > 1)

    def running(self, active):
        for widget in self.inputs:
            widget.setEnabled(not active)
        self.action.setText("Cancel export" if active else "Extract package")

    def picker_busy(self, busy):
        self.pick.setDisabled(busy)
        self.detect.setDisabled(busy)

    def progress(self, percent, message):
        self.bar.setValue(percent)
        self.message.setText(self.message.fontMetrics().elidedText(message, Qt.TextElideMode.ElideRight, 420))
        self.log(message)

    def log(self, text):
        self.logs = (self.logs + [text])[-250:]

    def set_package(self, name):
        self.pkg.setText(name)

    def picker(self, packages):
        d = W.QDialog(self)
        d.setWindowTitle("Installed apps")
        d.resize(460, 410)
        layout = W.QVBoxLayout(d)
        search = W.QLineEdit()
        search.setPlaceholderText("Search package IDs")
        items = W.QListWidget()
        layout.addWidget(search)
        layout.addWidget(items)

        def refresh(text):
            items.clear()
            items.addItems([n for n in packages if text.lower() in n.lower()])
            items.setCurrentRow(0)

        def choose():
            if items.currentItem():
                self.set_package(items.currentItem().text())
                d.accept()
        search.textChanged.connect(refresh)
        items.itemDoubleClicked.connect(lambda _: choose())
        refresh("")
        self.row(layout, self.btn("Detect open app", lambda: (d.reject(), self.c.pick(True))), None,
                 self.btn("Select", choose))
        d.exec()

    def settings_dialog(self):
        d = W.QDialog(self)
        d.setWindowTitle("USB connection")
        layout = W.QVBoxLayout(d)
        label = W.QLabel(GUIDE)
        label.setWordWrap(True)
        label.setMinimumWidth(420)
        layout.addWidget(label)
        path = W.QLineEdit(self.c.adb.path or "ADB not found")
        path.setReadOnly(True)
        layout.addWidget(path)

        def locate():
            filename, _ = W.QFileDialog.getOpenFileName(d, "Locate ADB", "", "ADB (adb.exe adb)")
            if filename:
                self.c.change_adb(filename)
                d.accept()
        self.row(layout, self.btn("Locate ADB…", locate), self.btn("Auto-detect", lambda: (self.c.change_adb(""), d.accept())))
        d.exec()

    def history(self):
        self.show_log("History", ["   ·   ".join(row) for row in self.c.cfg["history"]], True)

    def show_log(self, title, lines, clear=False):
        d = W.QDialog(self)
        d.setWindowTitle(title)
        d.resize(620, 360)
        layout = W.QVBoxLayout(d)
        text = W.QPlainTextEdit()
        text.setReadOnly(True)
        text.setPlainText("\n".join(lines) or "No entries yet.")
        layout.addWidget(text)
        if clear:
            def reset():
                self.c.cfg["history"] = []
                self.c.save()
                d.accept()
            layout.addWidget(self.btn("Clear history", reset))
        d.exec()

    def collision(self):
        box = W.QMessageBox(self)
        box.setText("Archive already exists. Choose how to save this export.")
        replace = box.addButton("Overwrite", W.QMessageBox.ButtonRole.DestructiveRole)
        stamp = box.addButton("Add timestamp", W.QMessageBox.ButtonRole.AcceptRole)
        box.addButton(W.QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(stamp)
        box.exec()
        return {replace: "overwrite", stamp: "timestamp"}.get(box.clickedButton(), "cancel")

    def confirm(self, message):
        return W.QMessageBox.question(self, "REA", message) == W.QMessageBox.StandardButton.Yes

    def error(self, error):
        box = W.QMessageBox(self)
        box.setIcon(W.QMessageBox.Icon.Warning)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle(error.title)
        box.setText(str(error))
        box.setDetailedText(error.details)
        box.addButton(W.QMessageBox.StandardButton.Close)
        if error.title == "Package not found":
            pick = box.addButton("Pick app…", W.QMessageBox.ButtonRole.ActionRole)
            pick.clicked.connect(lambda: self.c.pick())
        box.exec()

    def success(self, target, report):
        box = W.QMessageBox(self)
        box.setWindowTitle("Export saved")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(str(target))
        if report["warnings"]:
            box.setIcon(W.QMessageBox.Icon.Warning)
            box.setInformativeText("\n".join(report["warnings"][:4]) + "\nSee README.md for details.")
        show = box.addButton("Open output folder", W.QMessageBox.ButtonRole.AcceptRole)
        box.addButton(W.QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() == show:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target.parent)))

    def closeEvent(self, event):
        if self.c.busy:
            event.ignore()
            self.c.close()
        else:
            self.c.remember()
            self.timer.stop()
            event.accept()

    def quit(self):
        self.timer.stop()
        W.QApplication.instance().quit()


def launch():
    app = W.QApplication(sys.argv)
    app.setApplicationName("REA")
    window = Window()
    window.show()
    return app.exec()
