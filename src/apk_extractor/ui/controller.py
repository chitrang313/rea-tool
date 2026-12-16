"""Shared desktop controller. UI calls are confined to the main thread."""
from datetime import datetime
import json
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
import threading
import time
from zipfile import BadZipFile

from ..core.adb_client import Adb, discover
from ..core.extractor import extract
from ..models import Cancelled, Job, UserError, check, status, validate

TITLE = "REA — APK & IL2CPP Extractor"
OPTIONS = [
    ("apks", "Base APK and all installed splits", True),
    ("native", "Additional native libraries for all ABIs", False),
    ("assets", "DEX, manifest and Unity data files", False),
    ("mask", "Mask device serial in both reports", True),
]
GUIDE = ("Connect an unlocked Android phone by USB. Enable USB debugging in Developer options "
         "and accept the prompt on the phone.\n\nREA looks for Android SDK Platform-Tools and Unity’s Android SDK. "
         "If needed, install Platform-Tools through Android Studio’s SDK Manager, then locate adb.exe on Windows or adb on macOS.")
COLORS = {"green": "#22C55E", "amber": "#F59E0B", "red": "#EF4444"}


def config_path():
    if sys.platform == "darwin":
        folder = Path.home() / "Library/Application Support"
    elif os.name == "nt":
        folder = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    else:
        folder = Path.home() / ".config"
    return folder / "REA" / "preferences.json"


def open_folder(folder):
    if os.name == "nt":
        os.startfile(str(folder))
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)])


def explain(error):
    if isinstance(error, UserError):
        return error
    if isinstance(error, FileExistsError):
        return UserError("Archive already exists", "Retry and choose another name or overwrite.", str(error))
    if isinstance(error, BadZipFile):
        return UserError("Unreadable APK", "Reconnect the device and retry. The transferred file may be incomplete.", str(error))
    if isinstance(error, OSError):
        return UserError("File operation failed", "Check disk space, permissions and whether the ZIP is open.", str(error))
    return UserError("Export could not finish", "Check your device, app selection and output folder.", f"{type(error).__name__}: {error}")


class Controller:
    def __init__(self, view, path=None):
        self.view = view
        self.path = path or config_path()
        try:
            self.cfg = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(self.cfg, dict):
                self.cfg = {}
        except (OSError, ValueError):
            self.cfg = {}
        self.cfg.setdefault("folder", str(Path.home() / "Desktop" if (Path.home() / "Desktop").is_dir() else Path.home()))
        self.cfg.setdefault("history", [])
        self.adb = Adb(discover(self.cfg.get("adb", "")))
        self.events = Queue()
        self.next_poll = 0
        self.devices = []
        self.selected = ""
        self.current = None
        self.poll_error = ""
        self.polling = self.busy = self.closing = False
        self.stop = threading.Event()
        self.attachments = ()

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(self.cfg, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            self.view.log("Could not save preferences. Check your profile folder.")

    def change_adb(self, path):
        if path and not Path(path).is_file():
            self.view.error(UserError("ADB not found", "Select the adb executable in platform-tools."))
            return
        self.cfg["adb"] = path
        self.adb = Adb(discover(path))
        self.devices = []
        self.poll_error = "Checking ADB"
        self.select("")
        self.next_poll = 0
        self.save()

    def select(self, serial):
        self.selected = serial
        color, text, self.current = status(self.devices, serial, self.poll_error)
        self.view.connection(color, text, self.devices, self.current)

    def spawn(self, task, callback):
        def run():
            try:
                result = task()
            except Exception as error:
                self.events.put((callback, (None, error)))
            else:
                self.events.put((callback, (result, None)))
        self.view.worker(run)

    def tick(self):
        for _ in range(100):
            try:
                func, args = self.events.get_nowait()
            except Empty:
                break
            func(*args)
        if self.closing:
            if not self.busy:
                self.view.quit()
            return
        if not self.polling and time.monotonic() >= self.next_poll:
            self.polling = True
            self.next_poll = time.monotonic() + 2
            client = self.adb

            def receive(devices, error):
                self.polling = False
                if client is not self.adb:
                    return
                self.devices = devices or []
                self.poll_error = explain(error).title if error else ""
                self.select(self.selected if any(d.serial == self.selected for d in self.devices) else "")
            self.spawn(client.devices, receive)

    def require_device(self):
        if self.current:
            return self.current.serial
        if not self.adb.path:
            self.view.settings_dialog()
        else:
            self.view.error(UserError(status(self.devices, self.selected, self.poll_error)[1],
                                      "Select a connected phone. Check the cable and USB debugging authorization."))
        return None

    def pick(self, active=False):
        serial = self.require_device()
        if not serial or self.busy:
            return
        self.view.picker_busy(True)
        client = self.adb

        def receive(result, error):
            self.view.picker_busy(False)
            if not self.current or self.current.serial != serial or self.busy:
                return
            if error:
                self.view.error(explain(error))
            elif active:
                self.view.set_package(result)
            else:
                self.view.picker(result)
        self.spawn(lambda: client.active(serial) if active else client.packages(serial), receive)

    def remember(self):
        _, folder, prefs = self.view.values()
        self.cfg.update(prefs)
        if folder and Path(folder).is_dir():
            self.cfg["folder"] = folder
        self.save()

    def start(self):
        if self.busy or not self.require_device():
            return
        package, folder, prefs = self.view.values()
        try:
            validate(package)
            if not folder or not Path(folder).is_dir():
                raise UserError("Choose an output folder", "Browse to an existing folder where REA can write files.")
        except UserError as error:
            self.view.error(error)
            return
        device, client = self.current, self.adb
        collision = "cancel"
        if (Path(folder) / (package + ".zip")).exists():
            collision = self.view.collision()
            if collision == "cancel":
                return
        job = Job(device, package, Path(folder), attachments=self.attachments, collision=collision, **prefs)
        self.remember()
        self.busy = True
        self.stop = threading.Event()
        self.view.running(True)
        self.view.progress(0, "Starting export")

        def confirm(text):
            answered = threading.Event()
            answer = []

            def ask():
                answer.append(False if self.stop.is_set() else self.view.confirm(text))
                answered.set()
            self.events.put((ask, ()))
            while not answered.wait(0.1):
                check(self.stop)
            return answer[0]

        def progress(pct, message):
            self.events.put((self.view.progress, (pct, message)))

        def done(result, error):
            self.busy = False
            self.view.running(False)
            version = "—"
            if error:
                state = "Cancelled" if isinstance(error, Cancelled) else "Failed"
                self.view.progress(0, state)
            else:
                target, report = result
                version = (report["splits"][0].get("manifest", {}).get("versionName")
                           or report["install"].get("versionName") or "—")
                state = report["status"]
            self.cfg["history"] = [[datetime.now().strftime("%Y-%m-%d %H:%M"), package, version, state],
                                   *self.cfg["history"]][:50]
            self.save()
            if self.closing or isinstance(error, Cancelled):
                return
            if error:
                self.view.error(explain(error))
            else:
                self.view.success(target, report)

        self.spawn(lambda: extract(client, job, self.stop, progress, confirm), done)

    def cancel(self):
        self.stop.set()
        self.view.log("Cancelling and removing staged files…")

    def close(self):
        if self.busy:
            if self.view.confirm("Cancel this export and close REA after cleanup?"):
                self.closing = True
                self.cancel()
        else:
            self.remember()
            self.view.quit()
