"""Markdown view of the same data stored in report.json."""
from html import escape


def cell(value):
    if value is None or value == "":
        return "Unknown"
    return escape(str(value)).replace("|", "\\|").replace("\n", " ").replace("\r", " ")


def table(lines, headers, rows):
    lines.extend(["", "| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)])
    for row in rows:
        lines.append("| " + " | ".join(map(cell, row)) + " |")
    lines.append("")


def render(r):
    base = r["splits"][0].get("manifest", {})
    install = r["install"]
    out = ["# REA · " + cell(r["package"]), "", "## Overview"]
    fields = [("Package", r["package"]), ("App", base.get("label")), ("Status", r["status"]),
              ("Version", base.get("versionName") or install.get("versionName")),
              ("Version code", base.get("versionCode") or install.get("versionCode")),
              ("Minimum SDK", base.get("minSdkVersion") or install.get("minSdk")),
              ("Target SDK", base.get("targetSdkVersion") or install.get("targetSdk")),
              ("Compile SDK", base.get("compileSdkVersion")), ("Model", r["device"]["model"]),
              ("Serial", r["device"]["serial"]), ("Exported", r["timestamp"])]
    table(out, ["Field", "Value"], fields)
    if r["warnings"]:
        out.extend(["## Warnings", ""] + ["- " + cell(w) for w in r["warnings"]] + [""])
    out.append("## Engine and scripting")
    fields = [("Engine", r["engine"]), ("Unity version", r["unity_version"]),
              ("Backend", r["backend"]), ("Primary ABI", r["primary_abi"])]
    meta = r["metadata"]
    if meta:
        fields += [(key, meta[key]) for key in ("magic", "valid_magic", "version", "size")]
        fields += [(key, (meta["counts"] or {}).get(key)) for key in ("types", "methods", "fields", "string_literals")]
    table(out, ["Property", "Value"], fields)
    out.append("## Exported files")
    table(out, ["Archive path", "Source", "Bytes", "SHA-256"],
          ((a["path"], a["source"], a["size"], a["sha256"]) for a in r["artifacts"]))
    out.extend(["## Installed APKs and signing", "", "Certificates are listed as found. Signatures have not been verified.", ""])
    table(out, ["Device path", "Bytes", "SHA-256", "Required split types"],
          ((s["device_path"], s["size"], s["sha256"], s.get("manifest", {}).get("requiredSplitTypes")) for s in r["splits"]))
    table(out, ["APK", "Scheme", "Certificate SHA-256", "Subject", "Issuer"],
          ((s["file"], c["scheme"], c["sha256"], c["subject"], c["issuer"])
           for s in r["splits"] for c in s.get("certificates", [])))
    out.append("## Android manifest and installation")
    table(out, ["Package manager field", "Value"], install.items())
    manifests = [(s["file"], s.get("manifest", {})) for s in r["splits"]]
    table(out, ["APK", "Component", "Name", "Exported attribute", "Launcher"],
          ((file, c["type"], c["name"], c["exported"] or "Unspecified", c["launcher"])
           for file, manifest in manifests for c in manifest.get("components", [])))
    out.extend(["### Permissions", ""] + ["- " + cell(p) for p in sorted({p for _, m in manifests for p in m.get("permissions", []) if p})])
    out.extend(["", "## Native libraries and DEX", "", "Stripped indicates no static symbol table was found.", ""])
    table(out, ["APK", "ABI", "Library", "Bytes", "Machine", "Bits", "Endian", "Build ID", "Stripped"],
          ([lib.get(key) for key in ("apk", "abi", "file", "size", "machine", "bits", "endian", "build_id", "stripped")]
           for lib in r["native"]))
    out.append(f"DEX files found — {len(r['dex'])}")
    table(out, ["APK", "DEX", "Uncompressed bytes"], ((d["apk"], d["file"], d["size"]) for d in r["dex"]))
    return "\n".join(out) + "\n"
