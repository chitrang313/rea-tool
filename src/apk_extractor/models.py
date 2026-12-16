from dataclasses import dataclass
from pathlib import Path
import re


class UserError(Exception):
    def __init__(self, title, message, details=""):
        super().__init__(message)
        self.title = title
        self.details = details


class Cancelled(Exception):
    pass


def check(stop):
    if stop.is_set():
        raise Cancelled()


@dataclass(frozen=True)
class Device:
    serial: str
    state: str
    model: str = ""

    @property
    def display(self):
        return f"{self.model or 'Android'} · {self.serial} ({self.state})"


@dataclass(frozen=True)
class Job:
    device: Device
    package: str
    directory: Path
    apks: bool = True
    native: bool = False
    assets: bool = False
    mask: bool = True
    attachments: tuple[Path, ...] = ()
    collision: str = "cancel"

    @property
    def target(self):
        return self.directory / (self.package + ".zip")


def validate(package):
    if (len(package) > 220 or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+", package)
            or re.match(r"(?i)(?:con|prn|aux|nul|com\d|lpt\d)\.", package)):
        raise UserError("Check the package ID", "Pick an installed app or enter an ID such as com.example.game.")


def status(devices, selected="", error=""):
    if error:
        return "amber", error, None
    if not devices:
        return "red", "No USB device", None
    device = next((d for d in devices if d.serial == selected), None)
    if device is None:
        if len(devices) > 1:
            return "amber", "Select a device", None
        device = devices[0]
    if device.state == "device":
        return "green", "Connected · " + (device.model or device.serial), device
    description = {"unauthorized": "Allow USB debugging on your phone",
                   "offline": "Offline · reconnect USB",
                   "recovery": "Restart Android normally"}
    return "amber", description.get(device.state, "Device unavailable"), None
