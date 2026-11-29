"""Qualify an in-place file overwrite and a fresh unmodified standard reader on private images."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import mmap
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time

from fixtures import DOS_FORMATS, FAT_FORMATS, FORMATS, digest, populate, run
import verify as readgate
from qemu_capture import request
from write_runner import writable_device, open_regular

OFFSET = 509
PATCH_BYTES = 43
SECTOR = 512


def private_copy(source, dest):
    with open_regular(source) as src, dest.open("xb") as target:
        shutil.copyfileobj(src, target, 1024 * 1024)


def disk_oracle(image, output, original, patch):
    """Independently locate both original file sectors by their unique byte strings."""
    if len(patch) != PATCH_BYTES or len(original) < 2 * SECTOR:
        raise ValueError("insufficient file data or incorrect mutation length")
    if original[OFFSET:SECTOR] == patch[:3] or original[SECTOR:OFFSET + PATCH_BYTES] == patch[3:]:
        raise ValueError("both sectors must have a measurable change")
    with open_regular(image) as source, mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ) as raw:
        locations = []
        for index in range(2):
            token = original[SECTOR * index:SECTOR * (index + 1)]
            start = raw.find(token)
            if start < 0 or start % SECTOR or raw.find(token, start + 1) != -1 or start in locations:
                raise ValueError("first two source sectors must have unique aligned occurrences in the disk")
            locations.append(start)
    private_copy(image, output)
    with output.open("r+b") as expected:
        expected.seek(locations[0] + OFFSET)
        expected.write(patch[:3])
        expected.seek(locations[1])
        expected.write(patch[3:])
    return [loc // SECTOR for loc in locations]


def same_image(actual, expected):
    with open_regular(actual) as a, open_regular(expected) as b:
        while True:
            block = a.read(1024 * 1024)
            if block != b.read(1024 * 1024):
                raise ValueError(f"whole-disk contents changed unexpectedly in {actual.name}")
            if not block:
                return


def external_read(directory, fmt, image, nested, root):
    directory.mkdir()
    files = (("/DOCS/HELLO.BIN", "host-readback.bin", nested),
             ("/EMPTY.BIN", "host-empty.bin", b""), ("/ROOT.BIN", "host-root.bin", root))
    if fmt in FAT_FORMATS:
        run("fsck.fat", "-n", image)
        for name, output, _ in files:
            run("mcopy", "-i", image, "::" + name, directory / output)
    elif fmt == "exfat":
        run("fsck.exfat", "-n", image)
        run(sys.executable, readgate.HERE / "fixtures.py", "extract", image, directory)
    else:
        run("e2fsck", "-fn", image)
        for name, output, _ in files:
            run("debugfs", "-R", "dump " + name + " " + output, image, cwd=directory)
    verified = {}
    for name, output, wanted in files:
        actual = (directory / output).read_bytes()
        if actual != wanted:
            raise ValueError(f"{fmt}: host reader disagrees on {name}")
        verified[name] = {"length": len(actual), "sha256": hashlib.sha256(actual).hexdigest()}
    return verified


def backend(disk, mode):
    args = writable_device(disk, flush=mode != "noflush")
    if mode != "flusherr":
        return args
    idx = args.index("-blockdev", args.index("-blockdev") + 1)
    node = {"driver": "blkdebug", "node-name": "inject", "image": "host-file",
            "inject-error": [{"event": "flush_to_disk", "state": 1, "iotype": "flush",
                              "errno": 5, "once": True, "immediately": True}]}
    raw = json.loads(args[idx + 1])
    raw["file"] = "inject"
    args[idx + 1] = json.dumps(raw)
    args[idx:idx] = ["-blockdev", json.dumps(node)]
    return args


def check_writer(rows, mode, patch, *, protected=False):
    wanted = {
        "write": ["MEDIA WRITE MISSING -2", "MEDIA WRITE GROW -27", "MEDIA WRITE 509 43",
                  "MEDIA WRITE READBACK 509 " + patch.hex()],
        "noflush": ["MEDIA NOFLUSH -95"],
        "flusherr": ["MEDIA FLUSHERR -5", "MEDIA QUARANTINE -5 -5"],
    }[mode]
    if mode == "write" and protected:
        wanted.insert(2, "MEDIA WRITE PROTECTED -13")
    if rows != ["MEDIA RAW -13", *wanted, "MEDIA COMPLETE 120"]:
        raise ValueError(f"{mode}: missing or unexpected writer receipts {rows!r}")


def write_stats(stream):
    nodes = request(stream, "query-blockstats")
    if len(nodes) != 1 or nodes[0].get("node-name") != "test-disk":
        raise ValueError("unexpected stats device")
    return {field: nodes[0]["stats"][field] for field in
            ("rd_operations", "wr_operations", "wr_bytes", "flush_operations",
             "failed_rd_operations", "failed_wr_operations", "failed_flush_operations")}


def capture_writer(out, qemu, kernel, disk, mode, patch, *, protected):
    out.mkdir()
    uart = out / "uart.bin"
    with tempfile.TemporaryDirectory(prefix="jnox-media-write-qmp-") as tmp, ExitStack() as stack:
        endpoint = Path(tmp) / "qmp"
        args = [qemu, "-machine", "virt,gic-version=2", "-cpu", "cortex-a72", "-smp", "1",
                "-accel", "tcg", "-m", "128M", "-nodefaults", "-display", "none", "-monitor", "none",
                "-no-reboot", "-serial", "file:" + str(uart), "-S", "-qmp", f"unix:{endpoint},server=on,wait=off",
                "-kernel", kernel, *backend(disk, mode)]
        readgate.write_json(out / "launch.json", list(map(str, args)))
        err = stack.enter_context((out / "stderr.txt").open("xb"))
        proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=err)
        try:
            deadline = time.monotonic() + 120
            while not endpoint.exists() and proc.poll() is None and time.monotonic() < deadline:
                time.sleep(.02)
            channel = stack.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
            channel.settimeout(10)
            channel.connect(str(endpoint))
            stream = stack.enter_context(channel.makefile("rwb", buffering=0))
            if "QMP" not in json.loads(stream.readline()):
                raise ValueError("invalid QMP greeting")
            request(stream, "qmp_capabilities")
            if any(write_stats(stream).values()):
                raise ValueError("disk counters already active before guest startup")
            request(stream, "cont")
            while proc.poll() is None and time.monotonic() < deadline:
                raw = uart.read_bytes() if uart.exists() else b""
                lines = [ln.rstrip(b"\r") for ln in raw.split(b"\n")[:-1]]
                if any(ln.startswith((b"MEDIA UNEXPECTED", b"NATIVE EL0 FAULT", b"NATIVE EL0 FAIL")) for ln in lines):
                    raise ValueError(f"{mode}: guest failure {lines[-4:]!r}")
                if b"MEDIA COMPLETE 120" in lines:
                    break
                time.sleep(.02)
            else:
                raise TimeoutError(f"{mode}: writer did not finish")
            rows = [ln.decode("ascii") for ln in lines if ln.startswith(b"MEDIA ")]
            check_writer(rows, mode, patch, protected=protected)
            stats = write_stats(stream)
            observed = tuple(stats[k] for k in ("wr_operations", "wr_bytes", "flush_operations", "failed_flush_operations"))
            expected = {"write": (2, 1024, 1, 0), "noflush": (0, 0, 0, 0), "flusherr": (2, 1024, 0, 1)}[mode]
            if (observed != expected or not stats["rd_operations"] or stats["failed_wr_operations"]
                    or stats["failed_rd_operations"]):
                raise ValueError(f"{mode}: invalid native block measurements {stats!r}")
            if proc.poll() is not None:
                raise ValueError("writer terminated before device observation")
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=10)
    return {"kernel_sha256": digest(kernel), "uart_sha256": digest(uart), "qmp": stats, "records": rows}


def package(out, mode, fmt, env):
    dest = out / f"package-{fmt}-{mode}"
    app_mode = "doswrite" if mode == "write" and fmt in DOS_FORMATS else mode
    run(sys.executable, "tools/build_native_el0.py", "--board", "virt", "--policy", "fifo",
        "--elf", out / "client.elf", "--arg", app_mode, "--priority", "7", "--peer-elf", out / "service.elf",
        "--peer-arg", "rw-" + fmt, "--peer-priority", "6", "--ipc-route", "0:1",
        "--block-write-owner", "1", "--console-write", "0", "--out", dest, cwd=readgate.ROOT, env=env)
    return dest / "kernel.elf"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="fresh output directory")
    parser.add_argument("--seed", help="hex seed for generated fixtures")
    parser.add_argument("--payload", type=Path, help="independent original nested file")
    parser.add_argument("--root-payload", type=Path, help="independent original root regular file")
    parser.add_argument("--patch", type=Path, help="independent exactly 43 new bytes at offset 509")
    parser.add_argument("--format", choices=FORMATS, help="test only the selected format")
    args = parser.parse_args()
    os.umask(0o077)
    out = args.out.resolve()
    out.mkdir(mode=0o700)
    seed = bytes.fromhex(args.seed) if args.seed else secrets.token_bytes(16)
    source, old, root_file = readgate.prepare(out, seed, args.payload, args.root_payload)
    if args.patch:
        with open_regular(args.patch) as f:
            patch = f.read(PATCH_BYTES + 1)
    else:
        patch = hashlib.shake_256(b"JNOX media update\0" + seed).digest(PATCH_BYTES)
    if len(patch) != PATCH_BYTES:
        parser.error("supply exactly 43 patch bytes")
    (out / "patch.bin").write_bytes(patch)
    updated = old[:OFFSET] + patch + old[OFFSET+len(patch):]
    env = dict(os.environ, CARGO_BUILD_JOBS="1", CARGO_NET_OFFLINE="true",
               CARGO_TARGET_DIR=str(out / "cargo"), JNOX_MEDIA_WRITE_HEX=patch.hex())
    qemu = shutil.which("qemu-system-aarch64")
    if not qemu:
        parser.error("qemu-system-aarch64 is required")
    for name, manifest in (("client", "examples/native-media-fs"), ("service", "services/media-fs")):
        run("sh", "sdk/native-aarch64/build-rust.sh", manifest + "/Cargo.toml", out / (name + ".elf"),
            env=env, cwd=readgate.ROOT)
    result = {"source": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=readgate.ROOT,
              text=True).strip(), "seed_hex": seed.hex(), "input_file_sha256": hashlib.sha256(old).hexdigest(),
              "updated_file_sha256": hashlib.sha256(updated).hexdigest(),
              "patch_sha256": hashlib.sha256(patch).hexdigest(), "formats": {}}
    for fmt in ((args.format,) if args.format else FORMATS):
        directory = out / fmt
        before, fmt_result = populate(directory, fmt, source)
        after = directory / "expected.raw"
        fmt_result["host_sector_lbas"] = disk_oracle(before, after, old, patch)
        if fmt in DOS_FORMATS and fmt_result["host_sector_lbas"] != fmt_result["dos_geometry"]["file_sector_lbas"]:
            raise ValueError(f"{fmt}: BPB and mshowfat disagree with unique source sector positions")
        fmt_result["expected_disk_sha256"] = digest(after)
        for mode in ("write", "noflush", "flusherr"):
            disk = directory / (mode + ".raw")
            private_copy(before, disk)
            ident = disk.stat()
            receipt = capture_writer(directory / (mode + "-vm"), qemu, package(out, mode, fmt, env),
                                     disk, mode, patch, protected=fmt in DOS_FORMATS)
            # Both data writes completed prior to the injected FLUSH error. The
            # VM-backed file can contain the successor despite the denied ACK.
            # Under this QEMU backend, read back the actual postimage separately.
            same_image(disk, before if mode == "noflush" else after)
            receipt["disk_sha256_after"] = digest(disk)
            if mode == "write":
                cold = readgate.boot(directory / "cold", qemu, readgate.build(out, fmt, "read", env),
                                     disk, "read", updated, root_file)
                same_image(disk, after)
                receipt["cold"] = cold
                receipt["external_files"] = external_read(directory / "standard-read", fmt, disk, updated, root_file)
                same_image(disk, after)
            if not os.path.samestat(ident, disk.stat()):
                raise ValueError("test disk was replaced between trials")
            fmt_result[mode] = receipt
            readgate.write_json(directory / (mode + "-receipt.json"), receipt)
        if digest(before) != fmt_result["sha256"]:
            raise ValueError("input snapshot was changed")
        result["formats"][fmt] = fmt_result
    readgate.write_json(out / "result.json", result)
    print(f"{len(result['formats'])} standard media overwrite campaigns passed.")


if __name__ == "__main__":
    main()
