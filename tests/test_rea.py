from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import tempfile
import threading
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from apk_extractor.models import Device, Job, UserError, Cancelled, status, validate
from apk_extractor.core.adb_client import Adb, discover, parse_devices, foreground
from apk_extractor.core.extractor import extract
from apk_extractor.core.unity_inspector import metadata, engine_version
from apk_extractor.ui.controller import Controller

PACKAGE = "org.example.test"
META = "assets/bin/Data/Managed/Metadata/global-metadata.dat"
LIB = "lib/arm64-v8a/libil2cpp.so"
MANIFEST = b"""<manifest xmlns:android="http://schemas.android.com/apk/res/android"
 package="org.example.test" android:versionName="1.1" android:versionCode="2">
 <uses-sdk android:minSdkVersion="23" android:targetSdkVersion="35"/>
 <uses-permission android:name="android.permission.INTERNET"/>
 <application android:label="REA Test"><activity android:name=".Main" android:exported="true">
 <intent-filter><action android:name="android.intent.action.MAIN"/>
 <category android:name="android.intent.category.LAUNCHER"/></intent-filter>
 </activity></application></manifest>"""
ELF = struct.pack("<16sHHIQQQIHHHHHH", b"\x7fELF\x02\x01\x01", 3, 183, 1, 0, 0, 0, 0, 64, 56, 0, 64, 0, 0)
DATA = b"UnityFS\0\0\0\0\x06" + b"5.x.x\0" + b"6000.3.10f1\0"


def elf_with_notes(*entries):
    """Minimal ARM64 shared library with a string table and a NOTE section."""
    notes = bytearray()
    for owner, payload in entries:
        name = owner + b"\0"
        notes += struct.pack("<III", len(name), len(payload), 3)
        notes += name + bytes(-len(name) % 4)
        notes += payload + bytes(-len(payload) % 4)
    strings = b"\0.shstrtab\0.note.test\0"
    blob = bytearray(ELF)
    blob.extend(strings)
    blob.extend(bytes(-len(blob) % 4))
    note_offset = len(blob)
    blob.extend(notes)
    blob.extend(bytes(-len(blob) % 8))
    struct.pack_into("<Q", blob, 40, len(blob))
    struct.pack_into("<HH", blob, 60, 3, 1)
    blob.extend(bytes(64))
    blob.extend(struct.pack("<IIQQQQIIQQ", 1, 3, 0, 0, 64, len(strings), 0, 0, 1, 0))
    blob.extend(struct.pack("<IIQQQQIIQQ", 11, 7, 0, 0, note_offset, len(notes), 0, 0, 4, 0))
    return bytes(blob)


def header(ver=39):
    stride = 12 if ver == 39 else 8
    buf = bytearray(8 + 31 * stride)
    struct.pack_into("<Ii", buf, 0, 0xFAB11BAF, ver)
    for index, width, num in [(0, 4 if ver == 39 else 8, 3), (5, 32 if ver == 29 else 36, 4), (11, 12, 2), (19, 88, 1)]:
        pos = 8 + index * stride
        struct.pack_into("<II", buf, pos, len(buf), width * num)
        if stride == 12:
            struct.pack_into("<I", buf, pos + 8, num)
        buf.extend(bytes(width * num))
    return bytes(buf)


class Fake:
    def __init__(self, source):
        self.source = source
        self.pulls = []

    def paths(self, serial, package, stop):
        return ["/data/app/" + p.name for p in sorted(self.source.glob("*.apk"))]

    def run(self, serial, *args, **kwargs):
        return "versionCode=2 minSdk=23 targetSdk=35\nversionName=1.1\nflags=[ TEST ]\nfirstInstallTime=2026-12-01 10:10:10\n"

    def size(self, serial, remote, stop):
        return (self.source / Path(remote).name).stat().st_size

    def pull(self, serial, remote, local, stop):
        self.pulls.append(serial)
        shutil.copyfile(self.source / Path(remote).name, local)


class AndroidTests(unittest.TestCase):
    def test_states(self):
        phones = parse_devices("List of devices attached\nAA device usb:1 model:My_Phone\nBB offline\nCC unauthorized\n"
                               "emulator-5554 device\n192.0.2.1:5555 device\n")
        self.assertEqual(len(phones), 3)
        self.assertEqual(status(phones)[0], "amber")
        self.assertEqual(status(phones, "AA")[2].model, "My Phone")
        self.assertIn("Offline", status(phones, "BB")[1])
        self.assertIn("Allow", status(phones, "CC")[1])
        self.assertEqual(status([])[0], "red")
        self.assertEqual(status(phones[:1])[0], "green")
        self.assertEqual(status([], error="Missing")[0], "amber")

    def test_discovery(self):
        import sys
        with patch.dict(os.environ, {"REA_ADB_PATH": sys.executable}):
            self.assertEqual(discover("missing/path"), str(Path(sys.executable).resolve()))

    def test_paths_and_missing(self):
        client = Adb("test")
        event = threading.Event()
        with patch.object(client, "run", return_value="package:/a/split.apk\npackage:/a/base.apk\n") as run:
            self.assertEqual(client.paths("phone", PACKAGE, event), ["/a/base.apk", "/a/split.apk"])
            run.assert_called_once_with("phone", "shell", "pm", "path", PACKAGE, stop=event)
        for text in ("", "package:/dir/../base.apk", "package:/a/hi;cat.apk"):
            with patch.object(client, "run", return_value=text), self.assertRaises(UserError):
                client.paths("phone", PACKAGE, event)

    def test_invalid_id(self):
        for value in ("", " ", ".org", "org.", "org..name", "org.a/name", "org.game&x", "CON.app", "a;echo"):
            self.assertRaises(UserError, validate, value)
        validate("io.example.game_2")

    def test_foreground(self):
        self.assertEqual(foreground("topResumedActivity=ActivityRecord{2 u0 org.game.run/.Activity t12}"), "org.game.run")
        self.assertEqual(foreground("mCurrentFocus=Window{3 u0 org.game.run/.Activity}"), "org.game.run")

    def test_version_and_null(self):
        self.assertEqual(engine_version(DATA), "6000.3.10f1")
        self.assertIsNone(engine_version(b"UnityFS\0"))
        self.assertFalse(metadata(b"xx", 2)["valid_magic"])
        for version in (29, 31, 39):
            data = header(version)
            result = metadata(data, len(data))
            self.assertEqual(result["counts"], {"string_literals": 3, "types": 1, "methods": 4, "fields": 2})
            self.assertIsNone(metadata(data, 12)["counts"])
        self.assertIsNone(metadata(header(108), 9999)["counts"])

    def test_v39_corrupt_count(self):
        data = bytearray(header())
        struct.pack_into("<I", data, 16, 12345)
        self.assertIsNone(metadata(data, len(data))["counts"])


class ExportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.phone = self.root / "phone"
        self.phone.mkdir()
        self.out = self.root / "folder with spaces"
        self.out.mkdir()
        self.adb = Fake(self.phone)
        self.job = Job(Device("SERIAL_PRIVATE", "device", "Pixel"), PACKAGE, self.out)
        self.stop = threading.Event()
        self.apk("base.apk", {META: header(), "classes.dex": b"dex", "assets/bin/Data/data.unity3d": DATA})
        self.apk("split_config.arm64_v8a.apk", {LIB: ELF, "lib/arm64-v8a/libunity.so": ELF})
        self.apk("split_en.apk", {})

    def apk(self, name, files):
        with ZipFile(self.phone / name, "w") as z:
            z.writestr("AndroidManifest.xml", MANIFEST)
            for key, value in files.items():
                z.writestr(key, value)

    def only(self, files):
        for file in self.phone.glob("*.apk"):
            file.unlink()
        self.apk("base.apk", files)

    def export(self, **kwargs):
        return extract(self.adb, replace(self.job, **kwargs), self.stop)

    def test_default(self):
        path, report = self.export()
        self.assertEqual(path.name, "org.example.test.zip")
        self.assertEqual(set(self.adb.pulls), {"SERIAL_PRIVATE"})
        self.assertEqual(report["status"], "Complete")
        self.assertEqual(report["native"][0]["bits"], 64)
        self.assertEqual(report["backend"], "IL2CPP")
        self.assertEqual(report["unity_version"], "6000.3.10f1")
        self.assertEqual(report["splits"][0]["manifest"]["components"][0]["launcher"], True)
        self.assertEqual(len(report["dex"]), 1)
        with ZipFile(path) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(json.loads(z.read("report.json")), report)
            self.assertNotIn(b"SERIAL_PRIVATE", z.read("README.md") + z.read("report.json"))
            self.assertIn(b"android.permission.INTERNET", z.read("README.md"))
            self.assertEqual(len([n for n in z.namelist() if n.endswith(".apk")]), 3)
            self.assertNotIn("extras/dex/classes.dex", z.namelist())
            self.assertEqual(z.read("global-metadata.dat"), header())
            self.assertEqual(z.read("libil2cpp.so"), ELF)
            for item in report["artifacts"]:
                self.assertEqual(hashlib.sha256(z.read(item["path"])).hexdigest(), item["sha256"])
        self.assertEqual(list(self.out.iterdir()), [path])

    def test_two_split_export_with_binary_notes(self):
        (self.phone / "split_en.apk").unlink()
        other = (b"Vendor", b"\xff\x00\x81\xaa")
        lib = elf_with_notes((b"GNU", b"\x00\xfa\x01\xbc"), other)
        self.apk("split_config.arm64_v8a.apk", {LIB: lib, "lib/arm64-v8a/libother.so": elf_with_notes(other)})
        path, report = self.export()
        with ZipFile(path) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.read("libil2cpp.so"), lib)
            self.assertEqual(z.read("global-metadata.dat"), header())
            self.assertEqual(json.loads(z.read("report.json")), report)
            self.assertIn(b"00fa01bc", z.read("README.md"))
            for filename in ["base.apk", "split_config.arm64_v8a.apk"]:
                self.assertEqual(z.read("extras/splits/" + filename), (self.phone / filename).read_bytes())
        self.assertEqual([item["build_id"] for item in report["native"]], ["00fa01bc", None])
        self.assertEqual(report["status"], "Complete")

    def test_parser_bytes_are_safe_in_both_reports(self):
        with patch("apk_extractor.core.unity_inspector.elf",
                   side_effect=[{"build_id": b"\x00\xff\xcc"}, {"build_id": bytearray(b"\x83\xab") }]):
            path, report = self.export()
        self.assertEqual([item["build_id"] for item in report["native"]], ["00ffcc", "83ab"])
        with ZipFile(path) as z:
            self.assertEqual(json.loads(z.read("report.json")), report)
            self.assertIn(b"00ffcc", z.read("README.md"))
            self.assertIn(b"83ab", z.read("README.md"))

    def test_agent_guide_in_every_export(self):
        template = Path(__file__).resolve().parents[1] / "src/apk_extractor/core/Agent.md"
        expected = template.read_bytes()
        for term in ("Ghidra on Windows", "Hopper on macOS", "Game-Inspection.md"):
            self.assertIn(term, expected.decode("utf-8"))
        for label, files, include_apks in [
            ("split IL2CPP", None, True),
            ("partial IL2CPP", {META: header()}, False),
            ("Mono", {"assets/bin/Data/Managed/Assembly-CSharp.dll": b"mono"}, True),
            ("report only", {"classes.dex": b"data"}, False),
            ("embedded namesake", {"Agent.md": b"untrusted app data"}, True),
        ]:
            with self.subTest(label=label):
                if files is not None:
                    self.only(files)
                path, _ = self.export(apks=include_apks, collision="overwrite")
                with ZipFile(path) as z:
                    self.assertEqual(z.namelist().count("Agent.md"), 1)
                    self.assertEqual(z.read("Agent.md"), expected)
                    self.assertIsNone(z.testzip())

    def test_missing_guide_preserves_previous_export(self):
        self.job.target.write_bytes(b"existing")
        with patch.object(Path, "read_bytes", side_effect=FileNotFoundError("Agent.md")):
            with self.assertRaisesRegex(UserError, "Restore Agent.md"):
                self.export(collision="overwrite")
        self.assertEqual(self.job.target.read_bytes(), b"existing")
        self.assertEqual(list(self.out.iterdir()), [self.job.target])

    def test_opt_out_and_extras(self):
        attachment = self.root / "mapping.txt"
        attachment.write_text("test")
        path, report = self.export(apks=False, assets=True, native=True, attachments=(attachment,), mask=False)
        with ZipFile(path) as z:
            self.assertFalse(any(n.endswith(".apk") for n in z.namelist()))
            self.assertIn("extras/native_libs/arm64-v8a/libunity.so", z.namelist())
            self.assertIn("extras/dex/classes.dex", z.namelist())
            self.assertIn("extras/unity/data.unity3d", z.namelist())
            self.assertIn("extras/symbols/mapping.txt", z.namelist())
            self.assertEqual(len(z.namelist()), len(set(z.namelist())))
            self.assertIn(b"SERIAL_PRIVATE", z.read("report.json"))

    def test_all_abis(self):
        for abi in ("x86", "x86_64", "armeabi-v7a", "arm64-v8a"):
            self.only({f"lib/{abi}/libil2cpp.so": ELF, META: header()})
            _, report = self.export(collision="overwrite")
            self.assertEqual(report["primary_abi"], abi)
        self.only({"lib/x86/libil2cpp.so": ELF, LIB: ELF, META: header()})
        _, report = self.export(collision="overwrite", native=True)
        self.assertEqual(report["primary_abi"], "arm64-v8a")
        self.assertIn("extras/native_libs/x86/libil2cpp.so", [a["path"] for a in report["artifacts"]])

    def test_partial(self):
        for files in ({META: header()}, {LIB: ELF}):
            self.only(files)
            _, report = self.export(collision="overwrite")
            self.assertEqual(report["status"], "Partial")

    def test_unrecognized_metadata(self):
        self.only({META: b"not standard", LIB: ELF})
        path, report = self.export()
        self.assertEqual(report["status"], "With warnings")
        with ZipFile(path) as z:
            self.assertEqual(z.read("global-metadata.dat"), b"not standard")

    def test_mono(self):
        self.only({"assets/bin/Data/Managed/Assembly-CSharp.dll": b"mono"})
        path, report = self.export()
        self.assertEqual(report["backend"], "Mono")
        with ZipFile(path) as z:
            self.assertIn("Assembly-CSharp.dll", z.namelist())

    def test_non_unity(self):
        self.only({"classes.dex": b"bytes"})
        with self.assertRaises(Cancelled):
            extract(self.adb, self.job, self.stop, confirm=lambda msg: False)
        self.assertEqual(list(self.out.iterdir()), [])
        path, report = self.export(apks=False)
        self.assertEqual(report["backend"], "None detected")
        with ZipFile(path) as z:
            self.assertEqual(set(z.namelist()), {"Agent.md", "README.md", "report.json"})

    def test_existing(self):
        self.job.target.write_bytes(b"keep")
        with self.assertRaises(Cancelled):
            self.export()
        other, _ = self.export(collision="timestamp")
        self.assertNotEqual(other, self.job.target)
        self.assertEqual(self.job.target.read_bytes(), b"keep")
        self.export(collision="overwrite")
        self.assertNotEqual(self.job.target.read_bytes(), b"keep")

    def test_unplug(self):
        self.job.target.write_bytes(b"keep")
        with patch.object(self.adb, "pull", side_effect=UserError("Offline", "Disconnected")), self.assertRaises(UserError):
            self.export(collision="overwrite")
        self.assertEqual(self.job.target.read_bytes(), b"keep")
        self.assertEqual(list(self.out.iterdir()), [self.job.target])

    def test_cancel_during_write(self):
        self.job.target.write_bytes(b"keep")
        def update(pct, text):
            if pct > 63:
                self.stop.set()
        with self.assertRaises(Cancelled):
            extract(self.adb, replace(self.job, collision="overwrite"), self.stop, progress=update)
        self.assertEqual(self.job.target.read_bytes(), b"keep")
        self.assertEqual(list(self.out.iterdir()), [self.job.target])

    def test_race(self):
        def update(pct, text):
            if pct == 99:
                self.job.target.write_bytes(b"appeared")
        with self.assertRaises(FileExistsError):
            extract(self.adb, self.job, self.stop, progress=update)
        self.assertEqual(self.job.target.read_bytes(), b"appeared")

    def test_final_rename_failure(self):
        self.job.target.write_bytes(b"old")
        with patch("os.replace", side_effect=PermissionError), self.assertRaises(PermissionError):
            self.export(collision="overwrite")
        self.assertEqual(self.job.target.read_bytes(), b"old")
        self.assertEqual(list(self.out.iterdir()), [self.job.target])

    def test_low_disk(self):
        with patch("shutil.disk_usage", return_value=type("Disk", (), {"free": 0})()), self.assertRaises(UserError):
            self.export()
        self.assertFalse(self.adb.pulls)
        self.assertFalse(list(self.out.iterdir()))

    def test_short_transfer(self):
        with patch.object(self.adb, "size", return_value=3), self.assertRaises(UserError):
            self.export()
        self.assertEqual(list(self.out.iterdir()), [])

    def test_unsafe_entry(self):
        self.only({"lib/arm64-v8a/..\\outside.so": ELF})
        with self.assertRaises(UserError):
            self.export(native=True)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_controller_history(self):
        from unittest.mock import Mock
        view = Mock()
        view.values.return_value = (PACKAGE, str(self.out), {"apks": True, "mask": True})
        view.worker.side_effect = lambda fn: fn()
        config = self.root / "prefs.json"
        c = Controller(view, config)
        c.polling = True
        c.current = self.job.device
        c.adb = self.adb
        c.start()
        c.tick()
        self.assertFalse(c.busy)
        view.success.assert_called_once()
        saved = json.loads(config.read_text())
        self.assertEqual(saved["folder"], str(self.out))
        self.assertEqual(saved["history"][0][1:], [PACKAGE, "1.1", "Complete"])
        self.assertNotIn("SERIAL_PRIVATE", str(saved))


if __name__ == "__main__":
    unittest.main()
