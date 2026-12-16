"""Read bounded Android binary XML, resource labels and APK signing records.
Signing records identify certificates only. There is no signature verification.
"""
import hashlib
from pathlib import Path
import re
import struct
from xml.etree import ElementTree as ET

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs7

MAX_METADATA = 32 * 1024 * 1024
ANDROID = "{http://schemas.android.com/apk/res/android}"


def read_small(apk, name):
    if apk.getinfo(name).file_size > MAX_METADATA:
        raise ValueError(f"{name} is too large for inspection")
    return apk.read(name)


def u32(data, pos):
    return struct.unpack_from("<I", data, pos)[0]


def chunks(data, start, end):
    while start < end:
        kind, head, size = struct.unpack_from("<HHI", data, start)
        if not 8 <= head <= size <= end - start or end > len(data):
            raise ValueError("Bad Android chunk length")
        yield kind, head, start, start + size
        start += size


def string_pool(data, head, start, end):
    count, _, flags, offset = struct.unpack_from("<4I", data, start + 8)
    if count > (end - start - head) // 4:
        raise ValueError("Bad Android string index")

    def get(index):
        if index == 0xffffffff:
            return ""
        if index >= count:
            raise ValueError("Missing Android string")
        p = start + offset + u32(data, start + head + index * 4)
        if flags & 256:
            p += 2 if data[p] & 128 else 1
            n = data[p]
            p += 1
            if n & 128:
                n = ((n & 127) << 8) + data[p]
                p += 1
            encoding = "utf-8"
        else:
            n = struct.unpack_from("<H", data, p)[0]
            p += 2
            if n & 32768:
                n = ((n & 32767) << 16) + struct.unpack_from("<H", data, p)[0]
                p += 2
            n *= 2
            encoding = "utf-16le"
        if p + n > end or n > 1024 * 1024:
            raise ValueError("Invalid Android string length")
        return data[p:p + n].decode(encoding, "replace")
    return get


def binary_xml(data):
    kind, head, _, end = next(chunks(data, 0, len(data)))
    if kind != 3:
        raise ValueError("Expected Android XML")
    stack = []
    root = pool = None
    for kind, head, at, limit in chunks(data, head, end):
        if kind == 1:
            pool = string_pool(data, head, at, limit)
        elif kind == 0x102:
            if not pool or len(stack) > 100:
                raise ValueError("Invalid Android XML tree")
            p = at + head
            name, first, stride, count = struct.unpack_from("<IHHH", data, p + 4)
            if stride < 20 or p + first + stride * count > limit:
                raise ValueError("Invalid attribute sizes")
            node = ET.Element(pool(name))
            for i in range(count):
                attr = p + first + i * stride
                ns, key, raw, _, _, typ, val = struct.unpack_from("<IIIHBBI", data, attr)
                prefix = "{" + pool(ns) + "}" if ns != 0xffffffff else ""
                if raw != 0xffffffff:
                    text = pool(raw)
                elif typ == 3:
                    text = pool(val)
                elif typ == 1:
                    text = f"@{val:08x}"
                elif typ == 18:
                    text = "true" if val else "false"
                else:
                    text = str(val)
                node.set(prefix + pool(key), text)
            if stack:
                stack[-1].append(node)
            else:
                root = node
            stack.append(node)
        elif kind == 0x103:
            stack.pop()
    if root is None or stack:
        raise ValueError("Incomplete manifest")
    return root


def resource_label(data, rid):
    """Look up simple string resources, preferring the default locale."""
    kind, head, _, end = next(chunks(data, 0, len(data)))
    if kind != 2:
        return None
    pool = fallback = None
    for kind, size, start, limit in chunks(data, head, end):
        if kind == 1:
            pool = string_pool(data, size, start, limit)
        if kind != 0x200 or u32(data, start + 8) != rid >> 24:
            continue
        for typ, h, at, last in chunks(data, start + size, limit):
            if typ != 0x201 or data[at + 8] != (rid >> 16) & 255:
                continue
            count, entries = struct.unpack_from("<II", data, at + 12)
            idx, flags = rid & 65535, data[at + 9]
            if flags & 1 or idx >= count:
                continue
            if flags & 2:
                off = struct.unpack_from("<H", data, at + h + idx * 2)[0] * 4
                if off == 65535 * 4:
                    continue
            else:
                off = u32(data, at + h + idx * 4)
            if off == 0xffffffff:
                continue
            pos = at + entries + off
            if pos + 8 > last:
                continue
            sz, mode, key = struct.unpack_from("<HHI", data, pos)
            if mode & 1:
                continue
            if mode & 8:
                value_type, value = mode >> 8, key
            else:
                if pos + sz + 8 > last:
                    continue
                value_type, value = data[pos + sz + 3], u32(data, pos + sz + 4)
            if value_type == 3 and pool:
                fallback = pool(value)
                if data[at + 28:at + 30] == b"\0\0":
                    return fallback
    return fallback


def manifest(apk):
    data = read_small(apk, "AndroidManifest.xml")
    root = ET.fromstring(data) if data.lstrip().startswith(b"<") else binary_xml(data)
    app, sdk = root.find("application"), root.find("uses-sdk")

    def attr(node, field):
        return node.get(ANDROID + field) if node is not None else None

    label = attr(app, "label")
    if label and re.fullmatch("@[0-9a-fA-F]{8}", label) and "resources.arsc" in apk.namelist():
        try:
            label = resource_label(read_small(apk, "resources.arsc"), int(label[1:], 16)) or label
        except (ValueError, IndexError, struct.error, StopIteration):
            pass
    result = {"package": root.get("package"), "label": label, "split": root.get("split"),
              "permissions": [attr(e, "name") for e in root if e.tag.startswith("uses-permission")],
              "components": []}
    for field in ("versionCode", "versionName", "compileSdkVersion", "requiredSplitTypes", "splitTypes"):
        result[field] = attr(root, field)
    for field in ("minSdkVersion", "targetSdkVersion"):
        result[field] = attr(sdk, field)
    for component in list(app) if app is not None else []:
        if component.tag not in {"activity", "activity-alias", "service", "receiver", "provider"}:
            continue
        launcher = any(
            any(attr(a, "name") == "android.intent.action.MAIN" for a in f.findall("action"))
            and any(attr(c, "name") == "android.intent.category.LAUNCHER" for c in f.findall("category"))
            for f in component.findall("intent-filter"))
        result["components"].append({"type": component.tag, "name": attr(component, "name"),
                                     "exported": attr(component, "exported"), "launcher": launcher})
    return result


def blobs(block):
    p = 0
    while p < len(block):
        length = u32(block, p)
        p += 4
        if p + length > len(block):
            raise ValueError("Truncated certificate record")
        yield block[p:p + length]
        p += length


def signing_blocks(path, directory):
    if directory < 24:
        return
    with Path(path).open("rb") as file:
        file.seek(directory - 24)
        length, magic = struct.unpack("<Q16s", file.read(24))
        if magic != b"APK Sig Block 42":
            return
        if not 24 <= length <= min(MAX_METADATA, directory - 8):
            raise ValueError("Invalid APK signing block size")
        file.seek(directory - length - 8)
        if struct.unpack("<Q", file.read(8))[0] != length:
            raise ValueError("APK signing block sizes differ")
        data = file.read(length - 24)
    pos = 0
    while pos < len(data):
        n, ident = struct.unpack_from("<QI", data, pos)
        pos += 8
        if n < 4 or pos + n > len(data):
            raise ValueError("Invalid signer record")
        scheme = {0x7109871a: "v2", 0xf05368c0: "v3", 0x1b93ad61: "v3.1"}.get(ident)
        if scheme:
            signers = next(blobs(data[pos + 4:pos + n]))
            for signer in blobs(signers):
                signed = blobs(next(blobs(signer)))
                next(signed)
                for der in blobs(next(signed)):
                    yield scheme, x509.load_der_x509_certificate(der)
        pos += n


def signing(path, apk):
    records = []

    def record(scheme, cert):
        der = cert.public_bytes(serialization.Encoding.DER)
        records.append({"scheme": scheme, "sha256": hashlib.sha256(der).hexdigest(),
                        "subject": cert.subject.rfc4514_string(), "issuer": cert.issuer.rfc4514_string()})

    for name in apk.namelist():
        if re.fullmatch(r"META-INF/[^/]+\.(RSA|DSA|EC)", name, re.I):
            for cert in pkcs7.load_der_pkcs7_certificates(read_small(apk, name)):
                record("v1", cert)
    for scheme, cert in signing_blocks(path, apk.start_dir):
        record(scheme, cert)
    return records


def package_info(text):
    result = {}
    for name in ("versionName", "versionCode", "minSdk", "targetSdk", "firstInstallTime",
                 "lastUpdateTime", "flags", "primaryCpuAbi"):
        match = re.search(r"(?m)^\s*" + name + r"=([^\r\n]+)", text)
        if match:
            result[name] = match[1].strip().split()[0] if name == "versionCode" else match[1].strip()
    return result
