"""Exercise the persistent Tiles client's Wayland keyboard, buffer and frame callback.

The caller supplies the unchanged six-slot package and invokes exercise(1, ...)
and exercise(2, ...) in the same boot, with a fully visible, ready Mosaic window
and the tablet already parked at (2, 2). The receipt contains named observations
from Tiles' exported witness. A completed frame means wl_callback.done on the
client's existing connection; this probe does not measure Tiles' scanout pixels.
"""
import hashlib
import struct
import subprocess
import time

from native_amc_roots import private_spaces
from qemu_capture import journal_location, request


def role_witness_address(kernel, client, slot, symbol, expected_size):
    # native_el0_mmu.rs: Space is repr(C) with the five page tables root, low,
    # image[2], stack, then a contiguous image_ram indexed by VA - IMAGE_LO.
    # Use the linked size, including its stack, to stride to the selected slot. Never
    # read Space itself or copy a page of unrelated client/server data.
    lines = subprocess.check_output(
        ["aarch64-linux-gnu-nm", "-S", "--defined-only", kernel], text=True
    ).splitlines()
    spaces = [row for line in lines if len(row := line.split()) == 4
              and row[2] in ("B", "b") and private_spaces(row[3])]
    if len(spaces) != 1:
        raise ValueError("ambiguous linked native address spaces")
    base, size = (int(field, 16) for field in spaces[0][:2])
    stride, remainder = divmod(size, 6)
    image_offset = 5 * 4096
    if (remainder or base % 4096 or stride % 4096 or stride < image_offset + 0x400000
            or not 0x40200000 <= base < base + size <= 0x48000000):
        raise ValueError("unexpected six-slot native address-space layout")
    va, length = journal_location(client, symbol)
    if not 0 <= slot < 6 or length != expected_size or va % 8 or not 0x400000 <= va < va + length <= 0x800000:
        raise ValueError("unexpected role witness layout")
    return base + slot * stride + image_offset + va - 0x400000


FIELDS = {"role": 0, "stage": 1, "failure_line": 2, "display_error": 4,
          "configures": 9, "configure_serial": 10, "focused": 13, "x_presses": 14,
          "key_serial": 16, "commits": 17, "releases": 18, "callbacks": 19,
          "pixel_hash": 20, "close_seen": 25, "key_releases": 27, "keycode": 30}


class TilesProbe:
    def __init__(self, work, manifest):
        slots = manifest["slots"]
        if len(slots) != 6 or slots[2]["slot"] != 2:
            raise ValueError("Tiles requires the six-slot rotation profile")
        package = work / "package"
        client = package / slots[2]["elf"]
        if hashlib.sha256(client.read_bytes()).hexdigest() != slots[2]["elf_sha256"]:
            raise ValueError("Tiles differs from the packaged ELF")
        self.address = role_witness_address(package / "kernel.elf", client, 2, "wayland_client_witness", 256)
        self.previous = None

    def exercise(self, gen, qmp, proc, tablet, private, receipt, tick):
        if gen != (1 if self.previous is None else 2) or gen > 2:
            raise ValueError("unexpected Tiles observation order")
        case = {"generation": gen, "stage": "waiting for settled Tiles frame"}
        receipt.setdefault("tiles", []).append(case)
        path = private / "tiles-witness"

        def wait(predicate):
            while True:
                tick()
                request(qmp, "pmemsave", val=self.address, size=256, filename=str(path))
                words = struct.unpack("<32Q", path.read_bytes())
                sample = {key: words[i] for key, i in FIELDS.items()}
                if sample["failure_line"] or sample["display_error"] or sample["close_seen"] or sample["stage"] > 4:
                    raise ValueError("Tiles connection closed or failed during rotation")
                if sample["role"] == 2 and sample["stage"] == 4 and predicate(sample):
                    return sample
                time.sleep(.04)

        def key(value):
            proc.stdin.write(value)
            proc.stdin.flush()

        def settled(sample):
            return (sample["configures"] > 0 and sample["callbacks"] > 0 and
                    sample["releases"] == sample["callbacks"] == sample["commits"])

        start = wait(settled)
        if self.previous:
            for name in ("configures", "configure_serial", "x_presses", "key_releases",
                         "commits", "releases", "callbacks", "pixel_hash"):
                if start[name] != self.previous[name]:
                    raise ValueError("Tiles session changed across Xwayland replacement")
        if not start["focused"]:
            case["stage"] = "waiting for Tiles keyboard focus"
            key(b"n")
            wait(lambda s: s["focused"] == 1)
        case.update(stage="waiting for Tiles input and frame callback", before=start)
        key(b"x")
        end = wait(lambda s: settled(s) and s["focused"] == 1 and s["keycode"] == 45
                   and s["key_serial"] != start["key_serial"]
                   and s["x_presses"] == start["x_presses"] + 1
                   and s["key_releases"] == start["key_releases"] + 1
                   and s["commits"] == start["commits"] + 1
                   and s["pixel_hash"] != start["pixel_hash"])
        if (end["configures"], end["configure_serial"]) != (start["configures"], start["configure_serial"]):
            raise ValueError("Tiles reconfigured during its input observation")
        case.update(stage="restoring Mosaic focus", after=end)
        key(b"n")
        wait(lambda s: s["focused"] == 0)
        self.previous = end
        case["stage"] = "complete"
