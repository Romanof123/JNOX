"""Check named JNXSAFE2 replacement, redundant commit recovery and JNXSAFE1 compatibility."""
import argparse
import hashlib
import os
from pathlib import Path
import secrets
import shutil
import subprocess

import image as v1
import image_directory as v2
from verify import Packages, ROOT, boot, digest, payload, write_json, write_new


def stages(before, files, slot, new):
    """Expected full image after data, commit A, and commit B in a generation-1 replacement."""
    base = 1 + 4 * slot
    data = v1.set_sector(before, base + 3, v1.data_sector(new))
    commit = v2.record(slot, files[slot][0], 2, new)
    publish_a = v1.set_sector(data, base, commit)
    return data, publish_a, v1.set_sector(publish_a, base + 1, commit)


def run(args):
    os.umask(0o077)
    out = args.out.resolve()
    out.mkdir(mode=0o700)
    qemu = shutil.which("qemu-system-aarch64")
    if qemu is None:
        raise ValueError("qemu-system-aarch64 is required")
    if not 1 + args.count * 4 < args.sectors <= 4096:
        raise ValueError("test needs whole file slots and at least one external guard sector")
    seed = secrets.token_bytes(16) if args.seed is None else bytes.fromhex(args.seed)
    if not seed:
        raise ValueError("fixture seed must not be empty")
    initial = payload(args.initial, seed, b"config-v2\0", 61)
    calibration = payload(args.calibration, seed, b"calibration-v2\0", 209)
    successor = payload(args.replacement, seed, b"successor-v2\0", 303)
    if len({initial, calibration, successor}) != 3:
        raise ValueError("expected distinguishable config, calibration and successor")
    # Keep config in the last slot to exercise name lookup rather than fixed LBA selection.
    files = [(b"calibration", calibration)]
    files.extend((name, b"untouched:" + name) for name in (b"spare", b"fixture-id")[:args.count - 2])
    files.append((b"config", initial))
    config_slot = len(files) - 1
    base_lba = 1 + 4 * config_slot
    backing = hashlib.shake_256(b"v2-backing\0" + seed).digest(args.sectors * v1.SECTOR)
    original = v2.provision(backing, files)
    _, intermediate, committed = stages(original, files, config_slot, successor)
    calibration_committed = stages(original, files, 0, successor)[2]
    for name, data in (("initial.bin", initial), ("calibration.bin", calibration),
                       ("successor.bin", successor), ("provisioned.raw", original)):
        write_new(out / name, data)
    packages = Packages(out, out / "successor.bin")
    cases = {}
    readonly = (0, 0, 0)

    def fresh(name, image):
        path = out / f"{name}.raw"
        write_new(path, image)
        return path

    def trial(name, disk, mode, role, writable, expected, *, slot="config",
              counts=readonly, generation=None, data=None):
        caller_mode = "replace" if mode == "cut-a" else mode
        if slot == "calibration":
            caller_mode = "cal-" + caller_mode
        kernel = packages.get(caller_mode, role, writable)
        receipt = boot(qemu, kernel, out / name, disk, mode, writable, counts,
                       generation=generation, contents=data)
        if disk.read_bytes() != expected:
            raise ValueError(f"{name}: disk bytes differ from the independent expected image")
        receipt["file"] = "/safe/" + slot
        receipt["whole_disk_compared_bytes"] = len(expected)
        cases[name] = receipt

    def cold(name, disk, expected, generation, data, slot="config"):
        trial(name, disk, "read", "ro", False, expected, slot=slot,
              generation=generation, data=data)

    disk = fresh("config", original)
    trial("config-writer", disk, "replace", "rw", True, committed,
          counts=(3, 3, 0), generation=2)
    cold("config-reader", disk, committed, 2, successor)
    cold("config-unchanged-calibration", disk, committed, 1, calibration, "calibration")
    disk = fresh("calibration", original)
    trial("calibration-writer", disk, "replace", "rw", True, calibration_committed,
          slot="calibration", counts=(3, 3, 0), generation=2)
    cold("calibration-reader", disk, calibration_committed, 2, successor, "calibration")
    cold("calibration-unchanged-config", disk, calibration_committed, 1, initial)

    disk = fresh("cut", original)
    trial("cut-after-a", disk, "cut-a", "c2", True, intermediate, counts=(2, 2, 0))
    cold("cut-reader", disk, intermediate, 2, successor)
    cold("cut-neighbor", disk, intermediate, 1, calibration, "calibration")
    trial("cut-degraded-replace", disk, "degraded", "rw", True, intermediate)

    for copy, lba in (("a", base_lba), ("b", base_lba + 1)):
        # Constructed torn metadata, with the old checksum and the new generation.
        torn_record = committed[lba*512:lba*512+100] + original[lba*512+100:(lba+1)*512]
        torn = v1.set_sector(committed, lba, torn_record)
        disk = fresh("torn-" + copy, torn)
        cold("surviving-copy-" + copy, disk, torn, 2, successor)
        trial("degraded-replace-" + copy, disk, "degraded", "rw", True, torn)

    # A valid earlier bank for config remains available. The selected bank must validate.
    damaged = bytearray(committed)
    damaged[(base_lba + 3) * 512] ^= 0x40
    disk = fresh("bad-active", damaged)
    trial("corrupt-selected-payload", disk, "corrupt", "ro", False, damaged)
    cold("corrupt-selected-unchanged-neighbor", disk, damaged, 1, calibration, "calibration")
    # Both canonical copies are valid, but B ahead of A cannot be a normal publication cut.
    old_header = original[base_lba*512:(base_lba+1)*512]
    reverse = v1.set_sector(committed, base_lba, old_header)
    trial("reject-reversed-generations", fresh("reverse", reverse), "corrupt", "ro", False, reverse)
    trial("reader-rights", fresh("readonly", original), "deny", "ro", False, original)

    old = v1.provision(backing, initial)
    old_next = v1.set_sector(v1.set_sector(old, 2, v1.data_sector(successor)), 0, v1.header(2, successor))
    disk = fresh("v1", old)
    cold("v1-initial", disk, old, 1, initial)
    trial("v1-writer", disk, "replace", "rw", True, old_next, counts=(2, 2, 0), generation=2)
    cold("v1-reader", disk, old_next, 2, successor)

    result = {"source": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
              "emulator": subprocess.check_output([qemu, "--version"], text=True).splitlines()[0],
              "sector_count": args.sectors, "seed_hex": seed.hex(),
              "slot_names": [name.decode("ascii") for name, _ in files],
              "config_size": len(initial), "calibration_size": len(calibration), "successor_size": len(successor),
              "input_sha256": {name: digest(out / name) for name in
                               ("initial.bin", "calibration.bin", "successor.bin", "provisioned.raw")},
              "app_sha256": digest(out / "app.elf"), "broker_sha256": digest(out / "broker.elf"),
              "cut_broker_sha256": digest(out / "barrier-broker.elf"), "boots": cases}
    write_json(out / "result.json", result)
    print(f"{len(cases)} guest boots passed, complete disk compared after each boot.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="fresh private output directory")
    parser.add_argument("--seed", help="hex bytes for reproducible generated fixtures")
    parser.add_argument("--initial", type=Path, help="0..512 bytes for the original config")
    parser.add_argument("--calibration", type=Path, help="0..512 bytes for the adjacent named file")
    parser.add_argument("--replacement", type=Path, help="0..512 bytes for the new file")
    parser.add_argument("--sectors", type=int, default=23)
    parser.add_argument("--count", type=int, choices=(2, 3, 4), default=2)
    run(parser.parse_args())


if __name__ == "__main__":
    main()
