"""Verify two generations of packaged native x86-64 apps against their ELFs."""
import argparse
from pathlib import Path
import re
import struct

from x86_ipc_fault_trace import FOOTER


def elf_entry(path):
    with path.open("rb") as elf:
        header = elf.read(64)
    if (len(header) != 64 or header[:7] != b"\x7fELF\x02\x01\x01"
            or struct.unpack_from("<HHI", header, 16) != (2, 62, 1)):
        raise ValueError(f"{path} is not a little-endian x86-64 executable")
    entry, = struct.unpack_from("<Q", header, 24)
    if not 0x400000 <= entry < 0x401000:
        raise ValueError(f"{path} entry {entry:#x} is outside the user code page")
    return entry


def verify_native_trace(lines, entries):
    stream = iter(lines)

    def expect(wanted):
        actual = next(stream, None)
        if actual != wanted:
            raise ValueError(f"expected {wanted!r}, saw {actual!r}")

    expect("JNOX x86_64 LONG MODE")
    expect("NATIVE APPS")
    slots = {}
    for generation in (1, 2):
        for slot, base_status in ((0, 0x30), (1, 0x40)):
            line = next(stream, "")
            match = re.fullmatch(
                rf"LOAD {slot} ROUND {generation:016x} ENTRY {entries[slot]:016x} "
                r"CR3 ([0-9a-f]{16}) DATA ([0-9a-f]{16})", line)
            if not match:
                raise ValueError(f"unexpected load for slot {slot} generation {generation}: {line!r}")
            pages = tuple(int(field, 16) for field in match.groups())
            if any(page % 4096 or not 0x100000 <= page < 0x200000 for page in pages):
                raise ValueError(f"invalid supervisor backing page in {line!r}")
            if generation == 1:
                slots[slot] = pages
                if len({page for pair in slots.values() for page in pair}) != 2 * len(slots):
                    raise ValueError("aliased process root or writable backing page")
            elif pages != slots[slot]:
                raise ValueError(f"slot {slot} did not reuse its reclaimed pages")
            expect(f"EXIT {slot} CS {0x23:016x} CODE {base_status + generation:016x}")
            expect(f"WAIT {slot} CODE {base_status + generation:016x}")
            expect(f"FREE {slot}")
    expect("JNOX x86_64 READY")
    if next(stream, None) is not None:
        raise ValueError("unexpected output after READY")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("apps", type=Path, nargs=2, help="Rust ELF followed by C ELF")
    args = parser.parse_args()
    try:
        lines = args.capture.read_text(encoding="utf-8-sig").splitlines()
        if lines[-1:] == [FOOTER]:
            lines.pop()
        verify_native_trace(lines, [elf_entry(app) for app in args.apps])
    except (OSError, ValueError) as exc:
        parser.exit(1, f"native application replay failed: {exc}\n")
    print("PASS: recorded Rust and C native application lifecycles")
