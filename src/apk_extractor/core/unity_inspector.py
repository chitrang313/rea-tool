import struct
from elftools.elf.elffile import ELFFile


def metadata(data, size):
    valid = len(data) >= 8 and data[:4] == b"\xaf\x1b\xb1\xfa"
    version = struct.unpack_from("<i", data, 4)[0] if valid else None
    result = {"size": size, "magic": "0x" + data[:4][::-1].hex().upper(),
              "version": version, "valid_magic": valid, "counts": None}
    # Unknown layouts stay unknown. Unity 6.3's v39 has explicit section counts.
    if version not in (29, 31, 39):
        return result
    stride = 12 if version == 39 else 8
    header = 8 + 31 * stride
    if len(data) < header or struct.unpack_from("<I", data, 8)[0] != header:
        return result
    counts = {}
    last = header
    for idx, name, width in [(0, "string_literals", 4 if version == 39 else 8),
                             (5, "methods", 32 if version == 29 else 36),
                             (11, "fields", 12), (19, "types", 88)]:
        at = 8 + idx * stride
        start, length = struct.unpack_from("<II", data, at)
        if start < last or start + length > size or length % width:
            return result
        last = start + length
        count = length // width
        if stride == 12 and struct.unpack_from("<I", data, at + 8)[0] != count:
            return result
        counts[name] = count
    result["counts"] = counts
    return result


def engine_version(data):
    if not data.startswith(b"UnityFS\0"):
        return None
    parts = data[12:].split(b"\0", 2)
    if len(parts) == 3 and 1 <= len(parts[1]) < 64:
        return parts[1].decode("ascii", "replace")
    return None


def elf(stream):
    binary = ELFFile(stream)
    info = {"machine": binary["e_machine"], "bits": binary.elfclass,
            "endian": "little" if binary.little_endian else "big",
            "build_id": None, "stripped": None}
    if binary.num_sections() > 65536:
        raise ValueError("Section limit exceeded")
    info["stripped"] = True
    for section in binary.iter_sections():
        if section["sh_type"] == "SHT_SYMTAB":
            info["stripped"] = False
        if section["sh_type"] == "SHT_NOTE" and section["sh_size"] < 1024 * 1024:
            for note in section.iter_notes():
                # ELF note types are scoped to the owner. Other vendors also use type 3.
                if note["n_name"] == "GNU" and note["n_type"] == "NT_GNU_BUILD_ID":
                    raw = note["n_descdata"]
                    info["build_id"] = raw.hex() if raw else None
    return info
