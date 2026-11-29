"""Run the permissioned native block reader and headless controls under the shared lane lock."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys

here = Path(__file__).resolve().parent
root = here.parents[1]
sys.path.insert(0, str(root / "examples/native-xwayland-shm"))
from tmpfs_boot import boot, write_json


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def block_arguments(disk, readonly):
    args = ["-global", "virtio-mmio.force-legacy=false"]
    if disk is not None:
        args += ["-blockdev", json.dumps({"driver": "file", "node-name": "host-file",
                  "filename": str(disk), "read-only": readonly}),
                 "-blockdev", json.dumps({"driver": "raw", "node-name": "test-disk",
                  "file": "host-file", "read-only": readonly}),
                 "-device", "virtio-blk-device,drive=test-disk"]
    return args


def transcript(directory, disk_before, disk_after):
    lines = [line for line in (directory / "uart.bin").read_bytes().splitlines()
             if line.startswith(b"NATIVE BLOCK ")]
    capacities = [line for line in lines if re.fullmatch(rb"NATIVE BLOCK CAP [0-9]+", line)]
    if len(capacities) != 1:
        raise ValueError("expected exactly one observed capacity")
    capacity = int(capacities[0].split()[-1])
    indices = [0, capacity // 2, capacity - 1]
    if capacity < 3:
        raise ValueError("fixture needs three distinct sectors")
    data = {sector: bytearray() for sector in indices}
    ranges, completed = [], []
    for line in lines:
        if line == capacities[0]:
            continue
        if m := re.fullmatch(rb"NATIVE BLOCK DATA (\d+) (\d+) ((?:[0-9a-f]{2}){1,64})", line):
            sector, offset = int(m[1]), int(m[2])
            if sector not in data or offset != len(data[sector]) or offset + len(m[3]) // 2 > 512:
                raise ValueError("unexpected, duplicate or noncontiguous sector data")
            data[sector].extend(bytes.fromhex(m[3].decode("ascii")))
        elif m := re.fullmatch(rb"NATIVE BLOCK RANGE (\d+) (-?\d+) (\d+) (\d+)", line):
            ranges.append(list(map(int, m.groups())))
        elif m := re.fullmatch(rb"NATIVE BLOCK DONE (\d+) (\d+) (\d+) (\d+) (\d+) (\d+) (\d+)", line):
            completed.append(list(map(int, m.groups())))
        else:
            raise ValueError(f"unexpected device record: {line!r}")
    if ranges != [[capacity, -34, 0, 0]]:
        raise ValueError("invalid LBA must leave the submission index at zero")
    if completed != [[index, 512, n, n, 0, 513, 0] for n, index in enumerate(indices, 1)]:
        raise ValueError("device completion, length, status or queue cursor mismatch")
    destination = directory / "readbacks"
    destination.mkdir()
    for sector, payload in data.items():
        if len(payload) != 512:
            raise ValueError(f"incomplete guest bytes for sector {sector}")
        (destination / f"sector-{sector}.bin").write_bytes(payload)
    return {"capacity_sectors": capacity, "sector_bytes": 512, "sectors": indices,
            "read_lengths": [entry[1] for entry in completed], "completions": completed,
            "rejected_range": ranges[0], "disk_sha256_before": disk_before, "disk_sha256_after": disk_after}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="new output directory")
    parser.add_argument("--disk", type=Path, help="copy a supplied raw fixture into the output directory")
    parser.add_argument("--sectors", type=int, default=17, help="sectors in a generated disk")
    parser.add_argument("--seed", help="hex bytes for the generated fixture or independent input check")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir()
    qemu = shutil.which("qemu-system-aarch64")
    if not qemu:
        parser.error("qemu-system-aarch64 is required")
    disk = out / "disk.raw"
    fixture = [sys.executable, str(here / "fixture.py")]
    seed = args.seed
    if args.disk:
        shutil.copyfile(args.disk, disk)
    else:
        seed = seed or secrets.token_hex(16)
        subprocess.run([*fixture, "make", disk, "--sectors", str(args.sectors), "--seed", seed], check=True)
    image_hash = digest(disk)
    if args.disk and digest(args.disk) != image_hash:
        raise ValueError("input changed during the private copy")
    write_json(out / "fixture.json", {"sha256": image_hash, "bytes": disk.stat().st_size, "seed": seed})
    env = dict(os.environ, CARGO_BUILD_JOBS="1", CARGO_NET_OFFLINE="true", CARGO_TARGET_DIR=str(out / "cargo"))
    elf = out / "caller.elf"
    subprocess.run(["sh", "sdk/native-aarch64/build-rust.sh", str(here / "guest/Cargo.toml"), elf],
                   cwd=root, env=env, check=True)
    def package(name, roles, options):
        target = out / name
        subprocess.run([sys.executable, "tools/build_native_el0.py", "--board", "virt", "--policy", "fifo",
                        "--elf", elf, "--arg", roles[0], "--priority", "7", "--peer-elf", elf,
                        "--peer-arg", roles[1], "--peer-priority", "6", *options, "--out", target],
                       env=env, cwd=root, check=True)
        return target / "kernel.elf"

    kernel = package("granted", ["denied", "owner"], ["--block-read-owner", "1", "--console-write", "1"])
    positive = out / "read-only"
    exits = boot(qemu, kernel, positive, {0: 92, 1: 93}, False, block_arguments(disk, True))
    receipt = transcript(positive, image_hash, digest(disk))
    receipt.update(exits=exits, kernel_sha256=digest(kernel), caller_sha256=digest(elf))
    receipt_path = positive / "receipt.json"
    write_json(receipt_path, receipt)
    verified = subprocess.check_output([*fixture, "check", disk, "--receipt", receipt_path,
                    "--readbacks", positive / "readbacks", *(["--seed", seed] if seed else [])])
    verification = json.loads(verified)
    write_json(positive / "host-verification.json", verification)

    writable = out / "writable-control.raw"
    shutil.copyfile(disk, writable)
    controls = {}
    for name, device, expected_errno, status in [("absent", None, -19, 94), ("writable", writable, -30, 95)]:
        directory = out / name
        codes = boot(qemu, kernel, directory, {0: 92, 1: status}, False, block_arguments(device, False))
        rows = [row for row in (directory / "uart.bin").read_bytes().splitlines()
                if row.startswith(b"NATIVE BLOCK ")]
        if rows != [f"NATIVE BLOCK OPEN {expected_errno}".encode()]:
            raise ValueError(f"{name} control did not report the expected device rejection")
        controls[name] = {"exits": codes, "open_error": expected_errno}
    if digest(writable) != image_hash or digest(disk) != image_hash or (args.disk and digest(args.disk) != image_hash):
        raise ValueError("raw disk changed during the device trials")
    disabled = package("disabled-package", ["disabled", "disabled"], [])
    controls["disabled"] = {"exits": boot(qemu, disabled, out / "disabled", {0: 96, 1: 96}, False),
                            "kernel_sha256": digest(disabled)}
    write_json(out / "result.json", {"source": subprocess.check_output(["git", "rev-parse", "HEAD"],
               cwd=root, text=True).strip(), "read_only": receipt, "host": verification, "controls": controls})
    print("Compared all 1536 bytes from the three native reads; device and grant controls passed.")


if __name__ == "__main__":
    main()
