"""Record the linked six-role virt kernel and its private process backing."""
from pathlib import Path

import scheduling_footprint as elf
import virt_footprint

PAGE = 4096
IMAGE = (0x00400000, 0x00800000)
STACK = (0x01001000, 0x01011000)
TABLE_BYTES = 5 * PAGE  # repr(C) Space: root, low, two image tables, stack table
SPACE_BYTES = TABLE_BYTES + IMAGE[1] - IMAGE[0] + STACK[1] - STACK[0]


def image_ranges(path):
    data = Path(path).read_bytes()
    if not 64 <= len(data) <= 8 << 20 or data[:7] != b"\x7fELF\x02\x01\x01":
        raise ValueError(f"invalid packaged ELF size or identifier: {path}")
    header = elf.HEADER.unpack_from(data)
    if header[1:5] != (2, 183, 1, IMAGE[0]):
        raise ValueError(f"invalid native image target or entry: {path}")
    ranges = []
    end = IMAGE[0]
    for kind, flags, offset, va, _, size, mem, align in elf.entries(
            data, header[5], header[10], header[9], elf.PROGRAM, "program"):
        if kind != 1:
            continue  # EL1 also validates allowed non-load headers and the ABI note.
        if (not end <= va < va + mem <= IMAGE[1] or va % PAGE or align < PAGE
                or align & (align - 1) or va % align != offset % align
                or offset % PAGE or size > mem or offset + size > len(data)):
            raise ValueError(f"invalid process load extent: {path}")
        end = (va + mem + PAGE - 1) & -PAGE
        ranges.append({"flags": flags, "address": va, "filesz": size, "memsz": mem})
    if ([r["flags"] for r in ranges] != [5, 4, 6] or ranges[0]["address"] != IMAGE[0]
            or ranges[0]["filesz"] < 4):
        raise ValueError(f"invalid native process loads: {path}")
    return ranges


def record(package, kernel, slots):
    if len(slots) != 6:
        raise ValueError("expected six native address spaces")
    layout = virt_footprint.profile(kernel.read_bytes())
    writable = layout["segments"]["rw"]
    limit = writable["address"] + writable["memsz"]
    if limit > virt_footprint.BASE + (96 << 20):
        raise ValueError("linked kernel outside six-slot EL1 identity span")
    previous = None
    for slot in slots:
        root = slot["expected_ttbr0_el1"] & ((1 << 48) - 1)
        top = root + SPACE_BYTES
        if not writable["address"] <= root < top <= limit or (previous is not None and root != previous):
            raise ValueError("process backing outside kernel RW segment or incorrect Space stride")
        previous = top
        slot["loads"] = image_ranges(package / slot["elf"])
        slot["private_image_pa"] = [root + TABLE_BYTES, top - (STACK[1] - STACK[0])]
        slot["private_stack_pa"] = [slot["private_image_pa"][1], top]
    return {"ram": [0x40000000, virt_footprint.LIMIT], "linked_end": limit, "segments": layout["segments"],
            "process_image_va": list(IMAGE), "process_stack_va": list(STACK)}
