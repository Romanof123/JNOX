"""Pack the two independently linked AArch64 executables for the #509 QEMU bench."""

import argparse
from pathlib import Path
import struct


ELF = struct.Struct("<16sHHIQQQIHHHHHH")
PROGRAM = struct.Struct("<IIQQQQQQ")
TEE_ENTRY = 0x20000
FLASH_END = 0x04000000


def flash_segments(path, flash_start, flash_end, ram_start, ram_end):
    data = path.read_bytes()
    if len(data) < ELF.size:
        raise ValueError(f"{path}: truncated ELF header")
    ident, kind, machine, version, entry, offset, _, _, _, size, count, *_ = ELF.unpack_from(data)
    if (ident[:7], kind, machine, version, entry) != (b"\x7fELF\x02\x01\x01", 2, 183, 1, flash_start):
        raise ValueError(f"{path}: expected AArch64 executable with entry {flash_start:#x}")
    if not count or size != PROGRAM.size or offset + size * count > len(data):
        raise ValueError(f"{path}: invalid program headers")
    segments = []
    entry_is_code = False
    for index in range(count):
        kind, flags, source, virtual, physical, file_size, memory_size, _ = PROGRAM.unpack_from(
            data, offset + index * size
        )
        if kind != 1 or memory_size == 0:
            continue
        end = physical + memory_size
        if physical != virtual or file_size > memory_size or source + file_size > len(data):
            raise ValueError(f"{path}: inconsistent load segment {index}")
        if ram_start <= physical and end <= ram_end and not file_size:
            continue
        if not (flash_start <= physical and end <= flash_end and file_size == memory_size):
            raise ValueError(f"{path}: segment {index} outside its ROM or zero-initialized RAM range")
        if physical <= entry < end and flags & 1:
            entry_is_code = True
        segments.append((physical, data[source:source + file_size]))
    if not entry_is_code:
        raise ValueError(f"{path}: no executable segment covers the entry point")
    return segments


def pack(monitor, payload):
    segments = flash_segments(monitor, 0, TEE_ENTRY, 0x0e000000, 0x0e010000)
    segments += flash_segments(payload, TEE_ENTRY, FLASH_END, 0x0e010000, 0x0e020000)
    image = bytearray()
    for address, data in sorted(segments):
        if address < len(image):
            raise ValueError(f"overlapping flash segments at {address:#x}")
        image.extend(b"\xff" * (address - len(image)))
        image.extend(data)
    return image


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("monitor", type=Path)
    parser.add_argument("payload", type=Path)
    parser.add_argument("output", type=Path, help="new raw flash image for QEMU -bios")
    args = parser.parse_args()
    try:
        image = pack(args.monitor, args.payload)
        with args.output.open("xb") as stream:
            stream.write(image)
    except (ValueError, OSError) as error:
        parser.exit(1, f"{error}\n")
