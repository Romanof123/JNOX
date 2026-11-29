"""Run the named-file acceptance on private QEMU disks under the shared serial lock."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

from image import SECTOR, data_sector, header, provision, set_sector

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "verification/native-block"))
sys.path.insert(0, str(ROOT / "tools"))
from run import digest, write_json
from write_runner import open_regular, writable_device
from qemu_capture import request


def write_new(path, blob):
    with path.open("xb") as stream:
        stream.write(blob)


def payload(path, seed, tag, default_length):
    if path is None:
        return hashlib.shake_256(tag + seed).digest(default_length)
    with open_regular(path) as f:
        result = f.read(SECTOR + 1)
    if len(result) > SECTOR:
        raise ValueError("fixture exceeds the 512-byte file limit")
    return result


class Packages:
    def __init__(self, out, replacement):
        self.out = out
        self.env = dict(os.environ, CARGO_BUILD_JOBS="1", CARGO_NET_OFFLINE="true",
                        CARGO_TARGET_DIR=str(out / "cargo"), JNOX_SAFE_REPLACEMENT=str(replacement))
        self.cache = {}
        for name, manifest, options in (
            ("app", "examples/native-safety-volume", []),
            ("broker", "services/safety-volume", []),
            ("barrier-broker", "services/safety-volume", ["--features", "cut-test"]),
        ):
            subprocess.run(["sh", "sdk/native-aarch64/build-rust.sh", *options,
                            f"{manifest}/Cargo.toml", out / f"{name}.elf"],
                           cwd=ROOT, env=self.env, check=True)

    def get(self, mode, role, writable):
        key = (mode, role, writable)
        if key not in self.cache:
            grant = "write" if writable else "read"
            dest = self.out / f"package-{mode}-{role}-{grant}"
            broker = "barrier-broker" if role in ("cut", "c2") else "broker"
            subprocess.run([sys.executable, "tools/build_native_el0.py", "--board", "virt",
                            "--policy", "fifo", "--elf", self.out / "app.elf", "--arg", mode,
                            "--priority", "7", "--peer-elf", self.out / f"{broker}.elf",
                            "--peer-arg", role, "--peer-priority", "6", "--ipc-route", "0:1",
                            f"--block-{grant}-owner", "1", "--console-write", "0",
                            "--console-write", "1", "--out", dest],
                           cwd=ROOT, env=self.env, check=True)
            self.cache[key] = dest / "kernel.elf"
        return self.cache[key]


def read_block_stats(stream):
    rows = request(stream, "query-blockstats")
    if len(rows) != 1 or rows[0].get("node-name") != "test-disk":
        raise ValueError(f"unexpected QMP block device list: {rows}")
    fields = ("rd_operations", "wr_operations", "wr_bytes", "flush_operations",
              "failed_wr_operations", "failed_flush_operations")
    return {key: rows[0]["stats"][key] for key in fields}


def guest_lines(uart, mode):
    raw = uart.read_bytes() if uart.exists() else b""
    # Ignore an incomplete final UART line while polling.
    lines = raw.split(b"\n")[:-1]
    lines = [line.rstrip(b"\r") for line in lines]
    if any(line.startswith((b"NATIVE EL0 FAULT", b"NATIVE EL0 FAIL")) for line in lines):
        raise ValueError("kernel reported a guest fault")
    exits = [line for line in lines if line.startswith(b"NATIVE EL0 EXIT PID ")]
    if exits and exits != [b"NATIVE EL0 EXIT PID 0 120"]:
        raise ValueError(f"unexpected native process exit in {mode}: {exits!r}")
    rows = [line.decode("ascii") for line in lines if line.startswith(b"SAFE ")]
    if any(row.startswith("SAFE UNEXPECTED ") for row in rows):
        raise ValueError(f"{mode} client reported an unexpected result: {rows!r}")
    return rows


def verify_rows(rows, mode, generation=None, contents=None):
    # The broker stays resident. The kernel's full-package exit summary may
    # never be printed. This is the client's last checked userspace action.
    if mode not in ("cut", "cut-a") and rows and rows[-1] == "SAFE COMPLETE 120":
        rows = rows[:-1]
    elif mode not in ("cut", "cut-a", "replace"):
        raise ValueError("missing client completion marker")
    expected = ["SAFE RAW -13"]
    if mode != "corrupt":
        expected.append("SAFE NAME -2")
    if mode == "read":
        if rows[:3] != expected + [f"SAFE READ {generation} {len(contents)}"]:
            raise ValueError(f"missing named read or invalid generation/length: {rows!r}")
        result = bytearray()
        for row in rows[3:]:
            match = re.fullmatch(r"SAFE DATA (\d+) ((?:[0-9a-f]{2}){1,32})", row)
            if not match or int(match[1]) != len(result):
                raise ValueError(f"invalid or noncontiguous file readback: {row}")
            result.extend(bytes.fromhex(match[2]))
        if result != contents:
            raise ValueError("actual native file bytes differ from the independent fixture")
        return
    if mode == "replace":
        expected.append(f"SAFE ACK {generation}")
    elif mode in ("cut", "cut-a"):
        expected.append("SAFE CUT DATA_FLUSHED" if mode == "cut" else "SAFE CUT COMMIT_A_FLUSHED")
    else:
        code = {"deny": -13, "corrupt": -74, "noflush": -95, "ioerr": -5, "degraded": -30}[mode]
        expected.append(f"SAFE ERROR {code}")
        if mode == "ioerr":
            expected.append("SAFE QUARANTINED -5")
    if rows != expected:
        raise ValueError(f"{mode} expected {expected!r}; observed {rows!r}")


def backend(disk, writable, fail_flush):
    device = writable_device(disk, readonly=not writable)
    if fail_flush == "unsupported":
        return writable_device(disk, flush=False)
    if fail_flush:
        # raw -> blkdebug -> file lets raw's flush_to_disk event arm the
        # underlying filter. Only the identified flush gets a device EIO.
        raw = device.index("-blockdev", device.index("-blockdev") + 1)
        node = {"driver": "blkdebug", "node-name": "inject", "image": "host-file",
                "inject-error": [{"event": "flush_to_disk", "state": fail_flush, "iotype": "flush",
                                  "errno": 5, "once": True, "immediately": True}]}
        if fail_flush == 2:
            node["set-state"] = [{"event": "flush_to_disk", "state": 1, "new_state": 2}]
        raw_options = json.loads(device[raw + 1])
        raw_options["file"] = "inject"
        device[raw + 1] = json.dumps(raw_options)
        device[raw:raw] = ["-blockdev", json.dumps(node)]
    return device


def boot(qemu, kernel, directory, disk, mode, writable, io_counts,
         generation=None, contents=None, fail_flush=None):
    directory.mkdir()
    before = disk.stat()
    image_before = digest(disk)
    uart = directory / "uart.bin"
    with tempfile.TemporaryDirectory(prefix="jnox-safe-qmp-") as tmp:
        sock = Path(tmp) / "qmp"
        cmd = [qemu, "-machine", "virt,gic-version=2", "-cpu", "cortex-a72", "-smp", "1",
               "-accel", "tcg", "-m", "128M", "-nodefaults", "-display", "none", "-monitor", "none",
               "-no-reboot", "-serial", "file:" + str(uart), "-S",
               "-qmp", f"unix:{sock},server=on,wait=off", "-kernel", str(kernel),
               *backend(disk, writable, fail_flush)]
        write_json(directory / "launch.json", cmd)
        with (directory / "stderr.txt").open("xb") as err:
            started = time.time_ns()
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=err)
            try:
                deadline = time.monotonic() + 60
                while not sock.exists() and proc.poll() is None and time.monotonic() < deadline:
                    time.sleep(.01)
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as channel:
                    channel.settimeout(5)
                    channel.connect(str(sock))
                    with channel.makefile("rwb", buffering=0) as stream:
                        if "QMP" not in json.loads(stream.readline()):
                            raise ValueError("invalid QMP greeting")
                        request(stream, "qmp_capabilities")
                        initial = read_block_stats(stream)
                        if any(initial.values()):
                            raise ValueError("device counters nonzero before guest execution")
                        request(stream, "cont")
                        while proc.poll() is None and time.monotonic() < deadline:
                            rows = guest_lines(uart, mode)
                            if mode == "cut" and "SAFE CUT DATA_FLUSHED" in rows:
                                break
                            if mode == "cut-a" and "SAFE CUT COMMIT_A_FLUSHED" in rows:
                                break
                            if mode == "replace" and f"SAFE ACK {generation}" in rows:
                                break
                            if "SAFE COMPLETE 120" in rows:
                                break
                            time.sleep(.01)
                        else:
                            raise RuntimeError(f"{directory.name} did not reach its native terminal marker")
                        verify_rows(rows, mode, generation, contents)
                        reached = time.time_ns()
                        final = read_block_stats(stream)
                        observed = (final["wr_operations"], final["flush_operations"],
                                    final["failed_flush_operations"])
                        if observed != io_counts or final["wr_bytes"] != SECTOR * io_counts[0] or final["failed_wr_operations"] != 0:
                            raise ValueError(f"{directory.name}: QMP mutation counters differ: {final!r}")
                # An abrupt VM process stop avoids treating a normal QEMU exit/host
                # drain as the precondition for recovered file contents.
                if proc.poll() is not None:
                    raise RuntimeError("QEMU terminated before the controlled stop")
                proc.kill()
                if proc.wait(timeout=10) != -signal.SIGKILL:
                    raise RuntimeError("VM did not terminate on the requested SIGKILL")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=10)
    if not os.path.samestat(before, disk.stat()):
        raise ValueError("trial disk identity changed")
    receipt = {"case": directory.name, "kernel_sha256": digest(kernel), "vm_pid": proc.pid,
               "start_unix_ns": started, "observed_marker_unix_ns": reached,
               "reaped_unix_ns": time.time_ns(), "termination": "SIGKILL",
               "backing_dev": before.st_dev, "backing_ino": before.st_ino,
               "disk_before_sha256": image_before, "disk_after_sha256": digest(disk),
               "uart_sha256": digest(uart), "blockstats_before": initial,
               "blockstats_after": final, "records": rows}
    write_json(directory / "receipt.json", receipt)
    return receipt


def run(args):
    os.umask(0o077)
    out = args.out.resolve()
    out.mkdir(mode=0o700)
    qemu = shutil.which("qemu-system-aarch64")
    if qemu is None:
        raise ValueError("qemu-system-aarch64 is required")
    if not 3 <= args.sectors <= 4096:
        raise ValueError("use between 3 and 4096 sectors in the acceptance fixture")
    seed = secrets.token_bytes(16) if args.seed is None else bytes.fromhex(args.seed)
    if not seed:
        raise ValueError("fixture seed must not be empty")
    initial = payload(args.initial, seed, b"initial\0", 73)
    replacement = payload(args.replacement, seed, b"replacement\0", 137)
    if initial == replacement:
        raise ValueError("initial and replacement fixture files must differ")
    write_new(out / "initial.bin", initial)
    write_new(out / "replacement.bin", replacement)
    backing = hashlib.shake_256(b"backing\0" + seed).digest(args.sectors * SECTOR)
    base = provision(backing, initial)
    staged = set_sector(base, 2, data_sector(replacement))
    committed = set_sector(staged, 0, header(2, replacement))
    write_new(out / "provisioned.raw", base)
    write_new(out / "staged-expected.raw", staged)
    write_new(out / "committed-expected.raw", committed)
    write_json(out / "inputs.json", {"fixture_seed_hex": seed.hex(), "sectors": args.sectors,
               "initial_sha256": digest(out / "initial.bin"),
               "replacement_sha256": digest(out / "replacement.bin"),
               "provisioned_sha256": digest(out / "provisioned.raw")})
    packages = Packages(out, out / "replacement.bin")
    cases = {}

    def trial(name, disk, mode, role, writable, io, expected, *, generation=None,
              data=None, fail_flush=None):
        package = packages.get("replace" if mode == "cut" else mode, role, writable)
        receipt = boot(qemu, package, out / name, disk, mode, writable, io,
                       generation, data, fail_flush)
        actual = disk.read_bytes()
        if actual not in expected:
            raise ValueError(f"{name}: whole disk differs from every allowed image")
        receipt["allowed_image_match"] = expected.index(actual)
        receipt["whole_disk_compared_bytes"] = len(actual)
        cases[name] = receipt
        return actual

    def fresh(name, image):
        disk = out / f"{name}.raw"
        write_new(disk, image)
        return disk

    def cold(name, disk, image, generation, data):
        return trial(name, disk, "read", "ro", False, (0, 0, 0), [image],
                     generation=generation, data=data)

    # These pairs reuse the same file; the second VM has read-only device access.
    disk = fresh("ack", base)
    trial("ack-writer", disk, "replace", "rw", True, (2, 2, 0), [committed], generation=2)
    cold("ack-cold-reader", disk, committed, 2, replacement)
    disk = fresh("precommit", base)
    trial("cut-after-data-flush", disk, "cut", "cut", True, (1, 1, 0), [staged])
    cold("cut-cold-reader", disk, staged, 1, initial)

    # Exercise the opposite bank as well. Start from committed generation 2,
    # choose a different starting payload, and require actual generation 3.
    reverse = set_sector(set_sector(committed, 2, data_sector(initial)), 0, header(2, initial))
    gen3 = set_sector(set_sector(reverse, 1, data_sector(replacement)), 0, header(3, replacement))
    disk = fresh("reverse", reverse)
    trial("reverse-writer", disk, "replace", "rw", True, (2, 2, 0), [gen3], generation=3)
    cold("reverse-cold-reader", disk, gen3, 3, replacement)

    trial("reader-grant", fresh("denied", base), "deny", "ro", False, (0, 0, 0), [base])
    trial("no-flush", fresh("unsupported", base), "noflush", "rw", True,
          (0, 0, 0), [base], fail_flush="unsupported")
    disk = fresh("data-flush-error", base)
    phase1 = trial("failed-data-flush", disk, "ioerr", "rw", True, (1, 0, 1),
                   [base, staged], fail_flush=1)
    cold("failed-data-cold-reader", disk, phase1, 1, initial)
    disk = fresh("commit-flush-error", base)
    phase2 = trial("failed-commit-flush", disk, "ioerr", "rw", True, (2, 1, 1),
                   [staged, committed], fail_flush=2)
    if phase2 == committed:
        cold("failed-commit-cold-reader", disk, phase2, 2, replacement)
    else:
        cold("failed-commit-cold-reader", disk, phase2, 1, initial)

    # Constructed media damage, with the old, intact bank still on the disk.
    torn = set_sector(committed, 0, committed[:100] + base[100:SECTOR])
    broken_bank = bytearray(committed)
    broken_bank[2 * SECTOR] ^= 0x20
    for name, image in (("constructed-torn-commit", torn),
                        ("constructed-bad-active-bank", bytes(broken_bank)),
                        ("unprovisioned", bytes(len(base)))):
        trial(name, fresh(name, image), "corrupt", "ro", False, (0, 0, 0), [image])
    for name, src, expected in (("initial", args.initial, initial), ("replacement", args.replacement, replacement)):
        if src is not None and payload(src, seed, b"", 0) != expected:
            raise ValueError(f"the supplied {name} payload changed")
    result = {"source": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
              "emulator": subprocess.check_output([qemu, "--version"], text=True).splitlines()[0],
              "sdk_app_sha256": digest(out / "app.elf"), "broker_sha256": digest(out / "broker.elf"),
              "barrier_broker_sha256": digest(out / "barrier-broker.elf"), "boots": cases}
    write_json(out / "result.json", result)
    print(f"{len(cases)} guest boots passed with full disk comparison and live device counters.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="new private output directory")
    parser.add_argument("--seed", help="hex seed for synthetic fixture contents and spare sectors")
    parser.add_argument("--initial", type=Path, help="optional initial file bytes (0..512)")
    parser.add_argument("--replacement", type=Path, help="optional distinct successor bytes (0..512)")
    parser.add_argument("--sectors", type=int, default=17)
    run(parser.parse_args())


if __name__ == "__main__":
    main()
