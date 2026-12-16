import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import time

from ..models import Device, UserError, check, validate


def discover(saved=""):
    exe = "adb.exe" if os.name == "nt" else "adb"
    locations = [saved, os.getenv("REA_ADB_PATH"), shutil.which("adb")]
    roots = [os.getenv("ANDROID_HOME"), os.getenv("ANDROID_SDK_ROOT"),
             Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData/Local")) / "Android/Sdk",
             Path.home() / "Library/Android/sdk"]
    locations += [Path(p) / "platform-tools" / exe for p in roots if p]
    hub = (Path("/Applications/Unity/Hub/Editor") if sys.platform == "darwin"
           else Path(os.getenv("ProgramFiles", r"C:\Program Files")) / "Unity/Hub/Editor")
    sub = "Unity.app/Contents" if sys.platform == "darwin" else "Editor/Data"
    if hub.is_dir():
        locations += sorted(hub.glob(f"*/{sub}/PlaybackEngines/AndroidPlayer/SDK/platform-tools/{exe}"), reverse=True)
    for item in locations:
        if item and Path(item).is_file() and os.access(item, os.X_OK):
            return str(Path(item).resolve())
    return ""


def parse_devices(output):
    result = []
    for line in output.splitlines():
        fields = line.split()
        if len(fields) < 2 or fields[1] not in {"device", "unauthorized", "offline", "recovery", "sideload", "bootloader"}:
            continue
        serial, state = fields[:2]
        if ":" in serial or serial.startswith("emulator-") or "_adb-tls-" in serial:
            continue
        attrs = dict(token.split(":", 1) for token in fields[2:] if ":" in token)
        result.append(Device(serial, state, attrs.get("model", "").replace("_", " ")))
    return result


def foreground(output):
    for hint in ("topResumedActivity", "mResumedActivity", "ResumedActivity", "mCurrentFocus", "mFocusedApp"):
        for line in output.splitlines():
            if hint in line:
                match = re.search(r"([A-Za-z][\w]*(?:\.[\w]+)+)/", line)
                if match:
                    return match[1]
    return ""


class Adb:
    def __init__(self, path):
        self.path = path

    def run(self, serial, *args, timeout=15, stop=None):
        if not self.path:
            raise UserError("ADB not found", "Choose the platform-tools ADB executable in Settings.")
        command = [self.path] + (["-s", serial] if serial else []) + list(args)
        try:
            proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            raise UserError("Cannot start ADB", "Check the ADB path in Settings.", str(exc)) from exc
        deadline = time.monotonic() + timeout
        try:
            while True:
                if stop is not None:
                    check(stop)
                try:
                    out, err = proc.communicate(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() >= deadline:
                        raise UserError("ADB timed out", "Reconnect your device, check authorization and try again.",
                                        f"{args[0]} exceeded {timeout} seconds.")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            for pipe in (proc.stdout, proc.stderr):
                pipe.close()
        output = out.decode("utf-8", "replace")
        if proc.returncode:
            raise UserError("ADB command failed", "Check the USB connection and authorize this computer.",
                            (err.decode("utf-8", "replace") or output)[-3000:])
        return output

    def devices(self):
        return parse_devices(self.run("", "devices", "-l", timeout=3))

    def packages(self, serial):
        return sorted(line[8:].strip() for line in self.run(serial, "shell", "pm", "list", "packages", "-3").splitlines()
                      if line.startswith("package:"))

    def active(self, serial):
        for query in (("activity", "activities"), ("window", "windows")):
            try:
                match = foreground(self.run(serial, "shell", "dumpsys", *query))
                if match:
                    return match
            except UserError:
                continue
        raise UserError("Cannot detect the open app", "Unlock the phone, open the app or pick it from the list.")

    def paths(self, serial, package, stop):
        validate(package)
        try:
            text = self.run(serial, "shell", "pm", "path", package, stop=stop)
        except UserError as error:
            if error.details.strip() and "unknown package" not in error.details.lower():
                raise
            text = ""
        paths = list(dict.fromkeys(line[8:].strip() for line in text.splitlines() if line.startswith("package:")))
        if not paths:
            raise UserError("Package not found", f"{package} was not found on this phone. Use Pick app to choose an installed app.")
        for name in paths:
            if (not name.startswith("/") or not name.endswith(".apk") or ".." in PurePosixPath(name).parts
                    or not re.fullmatch(r"[/A-Za-z0-9._~+=@-]+", name)):
                raise UserError("Unexpected package path", "The phone returned an unsupported APK path.")
        return sorted(paths, key=lambda p: (PurePosixPath(p).name != "base.apk", p))

    def size(self, serial, remote, stop):
        try:
            return int(self.run(serial, "shell", "stat", "-c", "%s", remote, stop=stop).strip())
        except (ValueError, UserError):
            return None

    def pull(self, serial, remote, local, stop):
        self.run(serial, "pull", remote, str(local), timeout=300, stop=stop)
