"""USB-only export. Each job pins one serial, stages locally and commits once."""
from contextlib import ExitStack
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
from zipfile import ZipFile

from . import apk_inspector, unity_inspector
from .readme_builder import render
from ..models import Cancelled, UserError, check, validate

ABIS = ("arm64-v8a", "armeabi-v7a", "x86_64", "x86")
BUFFER = 1024 * 1024


def transfer(stream, stop, output=None):
    total = 0
    digest = hashlib.sha256()
    while True:
        check(stop)
        block = stream.read(BUFFER)
        if not block:
            break
        if output is not None:
            output.write(block)
        digest.update(block)
        total += len(block)
    return total, digest.hexdigest()


def space(folder, required):
    if shutil.disk_usage(folder).free < required + 4 * BUFFER:
        raise UserError("Not enough disk space", f"Free at least {required // BUFFER + 5} MB or choose another folder.")


def safe_name(name):
    if (not name or name in {".", ".."} or name.endswith((".", " ")) or
            re.search(r'[\x00-\x1f/\\:*?"<>|]', name) or
            re.match(r"(?i)^(con|prn|aux|nul|com\d|lpt\d)(\.|$)", name)):
        raise UserError("Unsupported file name", "A file has an unsafe or unsupported name. Check the package or attachment.")
    return name


def inspect(apks, report, job, stop, stage, progress):
    warnings = report["warnings"]
    metadata = mono = None
    binaries, extras = {}, []
    unity = False
    for index, (path, apk) in enumerate(apks):
        check(stop)
        progress(40 + index * 20 // len(apks), "Inspecting " + path.name)
        split = report["splits"][index]
        for field, reader in (("manifest", lambda: apk_inspector.manifest(apk)),
                              ("certificates", lambda: apk_inspector.signing(path, apk))):
            try:
                split[field] = reader()
            except Exception as exc:
                warnings.append(f"{path.name} • {field} unavailable ({type(exc).__name__}).")
        manifest = split.get("manifest", {})
        if manifest.get("package") and manifest["package"] != job.package:
            raise UserError("Package changed", "The APK belongs to another package. Refresh the app list and retry.")
        if job.apks:
            extras.append(("extras/splits/" + path.name, path, None))
        for entry in apk.infolist():
            check(stop)
            name = entry.filename
            portable = entry.orig_filename.replace("\\", "/")
            if portable.startswith("/") or ".." in portable.split("/") or "\0" in portable:
                raise UserError("Unsafe APK entry", "An APK contains an invalid internal path. Check the original build.")
            leaf = PurePosixPath(name).name
            item = (apk, entry)
            if name.startswith("assets/bin/Data/"):
                unity = True
            if name.endswith("/Managed/Metadata/global-metadata.dat") or name == "global-metadata.dat":
                if metadata is None:
                    metadata = item
                    with apk.open(entry) as fp:
                        report["metadata"] = unity_inspector.metadata(fp.read(512), entry.file_size)
                    if not report["metadata"]["valid_magic"]:
                        warnings.append("Metadata header is missing or non-standard. Counts are unavailable.")
                else:
                    warnings.append("Multiple metadata files found. Kept the first in base-first order.")
            if name.endswith("/Managed/Assembly-CSharp.dll") and mono is None:
                mono = item
            if name.startswith("assets/") and leaf in {"data.unity3d", "ScriptingAssemblies.json"}:
                if leaf == "data.unity3d" and not report["unity_version"]:
                    with apk.open(entry) as fp:
                        report["unity_version"] = unity_inspector.engine_version(fp.read(512))
                if job.assets:
                    extras.append(("extras/unity/" + leaf, *item))
            if job.assets and name == "AndroidManifest.xml":
                extras.append(("extras/unity/AndroidManifest.xml", *item))
            if re.fullmatch(r"classes\d*\.dex", name):
                report["dex"].append({"apk": path.name, "file": name, "size": entry.file_size})
                if job.assets:
                    extras.append(("extras/dex/" + leaf, *item))
            match = re.fullmatch(r"lib/([a-zA-Z0-9_-]+)/([^/]+\.so)", name)
            if not match:
                continue
            abi, lib = match.groups()
            safe_name(lib)
            record = {"apk": path.name, "abi": abi, "file": lib, "size": entry.file_size}
            report["native"].append(record)
            space(stage, entry.file_size)
            # Use a seekable temporary file to prevent repeated inflate on ELF seeks.
            with tempfile.TemporaryFile(dir=stage) as tmp, apk.open(entry) as src:
                transfer(src, stop, tmp)
                tmp.seek(0)
                try:
                    record.update(unity_inspector.elf(tmp))
                except Exception:
                    warnings.append(f"Could not read ELF details for {abi}/{lib}.")
            if lib == "libunity.so":
                unity = True
            if lib == "libil2cpp.so":
                binaries.setdefault(abi, item)
            if job.native:
                extras.append((f"extras/native_libs/{abi}/{lib}", *item))
    selected = next((abi for abi in ABIS if abi in binaries), next(iter(binaries), None))
    report["primary_abi"] = selected
    core = []
    if binaries or metadata:
        backend = "IL2CPP"
        if selected:
            core.append(("libil2cpp.so", *binaries[selected]))
            if selected != "arm64-v8a":
                warnings.append(f"ARM64 unavailable. Selected {selected}.")
            extras = [e for e in extras if e[1:] != binaries[selected]]
        if metadata:
            core.append(("global-metadata.dat", *metadata))
        if not selected or not metadata:
            missing = "libil2cpp.so" if not selected else "global-metadata.dat"
            warnings.append(f"Partial IL2CPP export. {missing} was not found in the installed splits.")
    elif mono:
        backend = "Mono"
        core.append(("Assembly-CSharp.dll", *mono))
        warnings.append("Unity Mono detected. Export includes Assembly-CSharp.dll.")
    else:
        backend = "Unknown" if unity else "None detected"
        warnings.append("No IL2CPP pair detected. Export includes reports and the selected extras.")
    report["backend"] = backend
    report["engine"] = "Unity" if unity or mono or binaries or metadata else "Native/Java or unknown"
    report["status"] = ("Partial" if backend == "IL2CPP" and len(core) != 2 else
                        "With warnings" if warnings else "Complete")
    for path in job.attachments:
        extras.append(("extras/symbols/" + safe_name(path.name), path, None))
    return core + extras


def _report_value(value):
    """Keep parser-provided binary values lossless and consistent in both reports."""
    if isinstance(value, (bytes, bytearray, memoryview)):
        return value.hex()
    if isinstance(value, dict):
        return {k: _report_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_report_value(v) for v in value]
    return value


def write_agent_guide(archive):
    """Always use the trusted template bundled with REA, never an APK entry."""
    try:
        guide = Path(__file__).with_name("Agent.md").read_bytes()
        if not guide.decode("utf-8").strip():
            raise ValueError("Agent.md is empty")
    except (OSError, ValueError) as exc:
        raise UserError("Missing or invalid export guide",
                        "Restore Agent.md from the REA package or reinstall REA.", str(exc)) from exc
    archive.writestr("Agent.md", guide)


def write_archive(target, items, report, stop, progress):
    required = sum(entry.file_size if entry is not None else src.stat().st_size for _, src, entry in items)
    space(target.parent, required)
    seen = set()
    with ZipFile(target, "x", allowZip64=True) as archive:
        check(stop)
        progress(61, "Adding Agent.md")
        write_agent_guide(archive)
        for index, (name, src, entry) in enumerate(items):
            check(stop)
            source = Path(src.filename).name + "!/" + entry.filename if entry is not None else src.name
            original = name
            counter = 1
            while name.casefold() in seen:
                counter += 1
                path = PurePosixPath(original)
                name = str(path.with_name(f"{path.stem}_{counter}{path.suffix}"))
            seen.add(name.casefold())
            progress(62 + index * 35 // max(len(items), 1), "Saving " + name)
            with (src.open(entry) if entry is not None else src.open("rb")) as fp:
                with archive.open(name, "w", force_zip64=True) as out:
                    size, digest = transfer(fp, stop, out)
            report["artifacts"].append({"path": name, "source": source, "size": size, "sha256": digest})
        check(stop)
        progress(98, "Writing README.md and report.json")
        report.update(_report_value(report))
        try:
            report_json = json.dumps(report, indent=2, ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise UserError("Cannot write report", "The app data was read, but REA could not format the report. "
                            "Share the technical details to diagnose the field.",
                            "\n".join([str(exc), *getattr(exc, "__notes__", [])])) from exc
        archive.writestr("README.md", render(report))
        archive.writestr("report.json", report_json + "\n")


def extract(adb, job, stop, progress=lambda pct, txt: None, confirm=lambda msg: True):
    validate(job.package)
    folder = job.directory
    if not folder.is_dir():
        raise UserError("Output folder unavailable", "Choose an existing writable folder.")
    if job.device.state != "device" or not job.device.serial:
        raise UserError("Device unavailable", "Select an authorized phone.")
    for item in job.attachments:
        if not item.is_file():
            raise UserError("Attachment missing", "Select your local symbols or mapping files again.")
    now = datetime.now().astimezone()
    target = job.target
    if target.exists():
        if job.collision == "timestamp":
            target = target.with_stem(f"{job.package}_{now:%Y%m%d_%H%M%S}")
        elif job.collision != "overwrite":
            raise Cancelled()
    if any(target.resolve() == path.resolve() for path in job.attachments):
        raise UserError("Choose a different attachment", "The output archive cannot also be an attachment.")
    serial = job.device.serial
    report = {"schema": 1, "timestamp": now.isoformat(timespec="seconds"), "package": job.package,
              "device": {"model": job.device.model, "serial": "Masked" if job.mask else serial},
              "install": {}, "splits": [], "warnings": [], "artifacts": [], "metadata": None,
              "unity_version": None, "native": [], "dex": []}
    check(stop)
    progress(1, "Checking package and disk space")
    try:
        temp = tempfile.TemporaryDirectory(dir=folder, prefix=".rea-")
    except OSError as exc:
        raise UserError("Cannot write here", "Choose another output folder.", str(exc)) from exc
    with temp as work:
        stage = Path(work)
        paths = adb.paths(serial, job.package, stop)
        sizes = [adb.size(serial, path, stop) for path in paths]
        space(folder, sum(max(0, n or 0) for n in sizes) * (2 if job.apks else 1))
        try:
            dump = adb.run(serial, "shell", "dumpsys", "package", job.package, stop=stop)
            report["install"] = apk_inspector.package_info(dump)
        except UserError:
            report["warnings"].append("Package installation details unavailable.")
        with ExitStack() as stack:
            apks = []
            for i, remote in enumerate(paths):
                check(stop)
                name = safe_name(PurePosixPath(remote).name)
                local = stage / name
                if local.exists():
                    local = stage / f"{i}_{name}"
                progress(5 + 34 * i // len(paths), "Pulling " + name)
                adb.pull(serial, remote, local, stop)
                with local.open("rb") as fp:
                    size, digest = transfer(fp, stop)
                if sizes[i] is not None and size != sizes[i]:
                    raise UserError("Incomplete transfer", "Reconnect the phone and retry the export.")
                report["splits"].append({"device_path": remote, "file": local.name, "size": size, "sha256": digest})
                apks.append((local, stack.enter_context(ZipFile(local))))
            if adb.paths(serial, job.package, stop) != paths:
                raise UserError("Installed splits changed", "Wait for the app update to finish and retry.")
            items = inspect(apks, report, job, stop, stage, progress)
            if report["backend"] != "IL2CPP" and not confirm(report["warnings"][-1] + "\n\nContinue with this export?"):
                raise Cancelled()
            partial = stage / "archive.tmp.zip"
            write_archive(partial, items, report, stop, progress)
        check(stop)
        progress(99, "Finalizing archive")
        with partial.open("rb+") as fp:
            os.fsync(fp.fileno())
        check(stop)
        if job.collision == "overwrite":
            os.replace(partial, target)
        elif os.name == "nt":
            os.rename(partial, target)
        elif os.sys.platform == "darwin":
            # RENAME_EXCL also works on external macOS volumes without hard links.
            import ctypes
            lib = ctypes.CDLL(None, use_errno=True)
            rename = lib.renamex_np
            rename.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
            rename.restype = ctypes.c_int
            if rename(os.fsencode(partial), os.fsencode(target), 4) != 0:
                err = ctypes.get_errno()
                raise OSError(err, os.strerror(err), str(target))
        else:
            os.link(partial, target)
    progress(100, "Saved " + target.name)
    return target, report
