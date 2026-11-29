"""Exercise native block writes, a device flush and a cold reader on one disposable copy."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import stat
import subprocess
import sys

from fixture import SECTOR_BYTES, check, make, parse_seed
from run import block_arguments, boot, digest, here, root, transcript, write_json


@contextmanager
def open_regular(source):
    if not stat.S_ISREG(source.lstat().st_mode):
        raise ValueError(f"expected a regular input file: {source}")
    fd = os.open(source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
                 | getattr(os, "O_BINARY", 0))
    with os.fdopen(fd, "rb") as src:
        if not stat.S_ISREG(os.fstat(src.fileno()).st_mode):
            raise ValueError(f"input is no longer a regular file: {source}")
        yield src


def snapshot(source, destination):
    """Copy a regular input to an exclusively created file. Never attach the input itself."""
    with open_regular(source) as src, destination.open("xb") as dest:
        shutil.copyfileobj(src, dest, 1024 * 1024)


def compare_disk(actual, expected):
    """Check every byte and both EOF positions; return the digest of the compared bytes."""
    measured = hashlib.sha256()
    with open_regular(actual) as disk, open_regular(expected) as oracle:
        offset = 0
        while True:
            observed = disk.read(1024 * 1024)
            wanted = oracle.read(1024 * 1024)
            if observed != wanted:
                raise ValueError(f"{actual.name} differs from the host image in the chunk starting at {offset}")
            if not observed:
                return measured.hexdigest()
            measured.update(observed)
            offset += len(observed)


def prepare_expected(before, after, payloads):
    middle, last = payloads
    sectors, tail = divmod(before.stat().st_size, SECTOR_BYTES)
    if tail or not 3 <= sectors < 2**64:
        raise ValueError("disk needs at least three whole sectors and a u64 capacity")
    snapshot(before, after)
    with after.open("r+b") as expected:
        samples = {expected.read(SECTOR_BYTES)}
        for index, path in ((sectors // 2, middle), (sectors - 1, last)):
            with path.open("rb") as stream:
                payload = stream.read(SECTOR_BYTES + 1)
            if len(payload) != SECTOR_BYTES:
                raise ValueError(f"{path.name} must contain exactly 512 bytes")
            expected.seek(index * SECTOR_BYTES)
            if expected.read(SECTOR_BYTES) == payload:
                raise ValueError(f"sector {index} would remain unchanged")
            if payload in samples:
                raise ValueError("postimage first, middle and final sectors must be distinguishable")
            samples.add(payload)
            expected.seek(index * SECTOR_BYTES)
            expected.write(payload)
    return sectors


DENIED = "NATIVE BLOCK DENIED -13 -13 -13"


def check_rows(raw, expected):
    rows = [line for line in raw.splitlines() if line.startswith(b"NATIVE BLOCK ")]
    if rows != [row.encode("ascii") for row in expected]:
        raise ValueError(f"native block records did not match the required ordered operations: {rows!r}")
    return [row.decode("ascii") for row in rows]


def writer_rows(n):
    return [DENIED, f"NATIVE BLOCK CAP {n}", "NATIVE BLOCK FEATURE 1",
            f"NATIVE BLOCK WRANGE {n} -34 0 0", "NATIVE BLOCK BUSY -16 1 1 0",
            f"NATIVE BLOCK WRITE {n // 2} 512 1 1 0 1 0",
            f"NATIVE BLOCK WRITE {n - 1} 512 2 2 0 1 0",
            "NATIVE BLOCK FLUSH 0 3 3 0 1 0"]


def writable_device(disk, *, readonly=False, flush=True):
    args = block_arguments(disk, readonly)
    args[-1] += ",config-wce=off,werror=report,write-cache=" + ("on" if flush else "off")
    return args


def build_packages(out, payloads):
    env = dict(os.environ, CARGO_BUILD_JOBS="1", CARGO_NET_OFFLINE="true",
               CARGO_TARGET_DIR=str(out / "cargo"), JNOX_BLOCK_PAYLOAD_MIDDLE=str(payloads[0]),
               JNOX_BLOCK_PAYLOAD_LAST=str(payloads[1]))
    writer, reader = out / "write-guest.elf", out / "read-guest.elf"
    for elf, manifest in ((writer, "write-guest"), (reader, "guest")):
        subprocess.run(["sh", "sdk/native-aarch64/build-rust.sh", here / manifest / "Cargo.toml", elf],
                       check=True, cwd=root, env=env)
    kernels = {}
    for name, elf, grant, role in (("writer", writer, "write", "writer"),
                                   ("cold-reader", reader, "read", "owner"),
                                   ("read-grant", writer, "read", "reader"),
                                   ("no-flush", writer, "write", "noflush")):
        dest = out / (name + "-package")
        grants = ["--console-write", "1"]
        if elf == writer:
            grants.extend(["--console-write", "0"])
        subprocess.run([sys.executable, "tools/build_native_el0.py", "--board", "virt", "--policy", "fifo",
                        "--elf", elf, "--arg", "denied", "--priority", "7",
                        "--peer-elf", elf, "--peer-arg", role, "--peer-priority", "6",
                        f"--block-{grant}-owner", "1", *grants, "--out", dest],
                       check=True, cwd=root, env=env)
        kernels[name] = dest / "kernel.elf"
    return kernels


def run(args):
    os.umask(0o077)
    out = args.out.resolve()
    out.mkdir(mode=0o700)
    qemu = shutil.which("qemu-system-aarch64")
    if qemu is None:
        raise ValueError("qemu-system-aarch64 is required")
    seed = args.seed or secrets.token_bytes(16)
    before, expected, disk = (out / name for name in ("preimage.raw", "expected.raw", "trial.raw"))
    inputs = []
    if args.disk is None:
        make(before, args.sectors, seed)
    else:
        snapshot(args.disk, before)
        inputs.append((args.disk, before))
    payloads = []
    for label, supplied in (("middle", args.payload_middle), ("last", args.payload_last)):
        target = out / (label + ".bin")
        if supplied is None:
            with target.open("xb") as stream:
                stream.write(hashlib.shake_256(b"JNOX write fixture\0" + label.encode() + seed).digest(SECTOR_BYTES))
        else:
            snapshot(supplied, target)
            inputs.append((supplied, target))
        payloads.append(target)
    sectors = prepare_expected(before, expected, payloads)
    snapshot(before, disk)
    pre_hash = compare_disk(disk, before)
    expected_hash = digest(expected)
    input_hashes = {path.name: digest(path) for path in payloads}
    for original, saved in inputs:
        compare_disk(original, saved)
    fixture = {"capacity_sectors": sectors, "preimage_sha256": pre_hash, "postimage_sha256": expected_hash,
               "generated_input_seed_hex": seed.hex(), "payload_sha256": input_hashes}
    write_json(out / "fixture.json", fixture)
    kernels = build_packages(out, payloads)
    kernel_hashes = {name: digest(kernel) for name, kernel in kernels.items()}
    if compare_disk(disk, before) != pre_hash or digest(expected) != expected_hash:
        raise ValueError("trial disk or expected postimage changed before the writer boot")
    identity = disk.stat()
    required = writer_rows(sectors)
    exits = boot(qemu, kernels["writer"], out / "writer", {0: 113, 1: 112}, False,
                 writable_device(disk), validate_complete=lambda raw: check_rows(raw, required))
    writer_hash = compare_disk(disk, expected)
    if writer_hash != expected_hash or not os.path.samestat(identity, disk.stat()):
        raise ValueError("writer changed the oracle or replaced the attached disk")
    writer = {"exits": exits, "observed_records": check_rows((out / "writer/uart.bin").read_bytes(), required),
              "postimage_sha256": writer_hash}
    write_json(out / "writer/receipt.json", writer)

    cold = out / "cold-reader"
    cold_exits = boot(qemu, kernels["cold-reader"], cold, {0: 92, 1: 93}, False, block_arguments(disk, True))
    cold_hash = compare_disk(disk, expected)
    if cold_hash != expected_hash or not os.path.samestat(identity, disk.stat()):
        raise ValueError("cold read changed the oracle or replaced the attached disk")
    receipt = transcript(cold, writer_hash, cold_hash)
    receipt["exits"] = cold_exits
    write_json(cold / "receipt.json", receipt)
    cold_check = check(expected, cold / "receipt.json", cold / "readbacks", None)
    write_json(cold / "host-verification.json", cold_check)

    controls = {}
    for name, package, readonly, flush, owner_exit, row in (
            ("read-grant", "read-grant", True, True, 114, f"NATIVE BLOCK READER {sectors} -13 -13 -13 0 0"),
            ("read-only-medium", "writer", True, True, 116, "NATIVE BLOCK OPEN -30"),
            ("no-flush", "no-flush", False, False, 115, f"NATIVE BLOCK NOFLUSH {sectors} -95 0 0 0")):
        control_disk = out / (name + ".raw")
        snapshot(before, control_disk)
        if compare_disk(control_disk, before) != pre_hash:
            raise ValueError("control preimage changed")
        required = [DENIED, row]
        codes = boot(qemu, kernels[package], out / name, {0: 113, 1: owner_exit}, False,
                     writable_device(control_disk, readonly=readonly, flush=flush),
                     validate_complete=lambda raw: check_rows(raw, required))
        if compare_disk(control_disk, before) != pre_hash:
            raise ValueError("control changed the disk")
        controls[name] = {"exits": codes, "observed_records": check_rows((out / name / "uart.bin").read_bytes(), required),
                          "disk_sha256": pre_hash}
    if digest(before) != pre_hash or any(digest(p) != input_hashes[p.name] for p in payloads):
        raise ValueError("an input snapshot changed")
    for original, saved in inputs:
        compare_disk(original, saved)
    result = {"source": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
              "fixture": fixture, "kernel_sha256": kernel_hashes, "writer": writer,
              "cold_readback": cold_check, "cold_exits": cold_exits, "cold_disk_sha256": cold_hash,
              "unchanged_sectors": sectors - 2, "complete_disk_bytes_compared_after_each_boot": sectors * SECTOR_BYTES,
              "controls": controls}
    write_json(out / "result.json", result)
    print(json.dumps(result))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="fresh private output directory")
    parser.add_argument("--disk", type=Path, help="regular file to copy as the initial disk")
    parser.add_argument("--payload-middle", type=Path, help="regular 512-byte input for the middle sector")
    parser.add_argument("--payload-last", type=Path, help="regular 512-byte input for the final sector")
    parser.add_argument("--sectors", type=int, default=17, help="capacity when generating a preimage")
    parser.add_argument("--seed", type=parse_seed, help="hex bytes for any generated inputs")
    run(parser.parse_args())


if __name__ == "__main__":
    main()
