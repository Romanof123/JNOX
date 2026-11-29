"""Build and cold-boot two isolated LockServer controls on the shared serial lane."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "resident"))
from diagnostics import BANNERS, FAULT, LIFECYCLE, TRAP
from package import SERVER_ARGS, sha
from runtime_image import from_receipt

ROLES = ("compositor", "xwayland", "lock-owner", "broker", "observer")
MARKERS = {"stale": ["SEEDED STALE", "PRECHECK STALE", "REPLACED STALE", "CLEAN STALE"],
           "live": ["SEEDED LIVE", "PRECHECK LIVE", "PRESERVED LIVE"]}
LOCK_LINE = re.compile(rb"(?m)^JNOX LOCK (" + b"|".join(
    m.encode() for case in MARKERS.values() for m in case) + rb")\r?\n")


def save(path, obj):
    path.write_text(json.dumps(obj, indent=2) + "\n")


def build(server_dir, out):
    server, comp, broker, probe = [out / (name + ".elf") for name in ("xwayland", "compositor", "broker", "probe")]
    image = from_receipt(server_dir, server)
    save(out / "server-image.json", image)
    env = dict(os.environ, CARGO_BUILD_JOBS="1", CARGO_NET_OFFLINE="true", CARGO_TARGET_DIR=str(out / "target"))

    def run(*cmd):
        subprocess.run(cmd, check=True, cwd=REPO, env=env)

    run("sh", "sdk/native-aarch64/build-rust.sh", "--local-socket", "services/wayland/Cargo.toml", comp)
    run("sh", "sdk/native-aarch64/build-rust.sh", "--features", "display-five-active,tmpfs", "services/socket/Cargo.toml", broker)
    run("sh", "sdk/native-aarch64/build.sh", "--local-socket", HERE / "probe.c", probe)
    return (comp, server, probe, broker, probe)


def package(out, mode, images):
    comp, server, seed, broker, observer = images
    dest = out / mode
    subprocess.run([sys.executable, "tools/build_native_el0.py", "--board", "virt", "--policy", "fifo",
                    "--display-five-active", "--nodename", "guest-x11", "--console-write", "1",
                    "--console-write", "2", "--console-write", "4", "--display-service", "0",
                    "--socket-service", "3", "--shared-fd", "--pointer-tablet", "--boot-utc-seconds", "2208988800",
                    "--tmpfs", "1:rw", "--tmpfs-x11-dir", "1", "--tmpfs", "2:rw", "--tmpfs", "4:ro",
                    "--ipc-route", "0:3", "--ipc-route", "1:3", "--ipc-route", "2:3", "--ipc-route", "4:3",
                    "--elf", comp, "--priority", "7", "--peer-elf", server, "--peer-priority", "5",
                    *("--peer-arg=" + item for item in SERVER_ARGS), "--env", "1:WAYLAND_DISPLAY=/wayland-0",
                    "--peer-elf", seed, "--peer-priority", "9", "--peer2-arg", mode,
                    "--peer-elf", broker, "--peer-priority", "10", "--peer-elf", observer, "--peer-priority", "8",
                    "--peer4-arg", mode, "--out", dest], check=True, cwd=REPO,
                   env=dict(os.environ, CARGO_BUILD_JOBS="1", CARGO_NET_OFFLINE="true"))
    manifest = json.loads((dest / "manifest.json").read_text())
    slots = manifest["slots"]
    grants = manifest["tmpfs"]
    if (len(slots) != 5 or grants["grants"] != {"1": "rw", "2": "rw", "4": "ro"}
            or grants["x11_socket_directory"]["bind_slot"] != 1 or
            slots[1]["argv"][1:] != list(SERVER_ARGS) or
            any(slots[i]["argv"][1:] != [mode] for i in (2, 4))):
        raise ValueError("unexpected lock-control profile")
    for i, (slot, original) in enumerate(zip(slots, images)):
        if slot["slot"] != i or sha(original) != slot["elf_sha256"] or sha(dest / slot["elf"]) != slot["elf_sha256"]:
            raise ValueError("unexpected packaged image")
    return dict(case=mode, completed=False, kernel_sha256=sha(dest / "kernel.elf"),
                elf_sha256=dict(zip(ROLES, (s["elf_sha256"] for s in slots))))


def line_position(events, line):
    rows = list(re.finditer(rb"(?m)^" + re.escape(line.encode()) + rb"\r?\n", events))
    if len(rows) != 1:
        raise ValueError("missing or duplicated " + line)
    return rows[0].start()


def check_order(events, mode, receipt):
    before = ["JNOX LOCK SEEDED " + mode.upper()]
    if mode == "stale":
        before.append("NATIVE EL0 RETIRED PID 2 90")
    order = before + ["JNOX LOCK PRECHECK " + mode.upper(), "NATIVE EL0 ENTERED PID 1"]
    if mode == "stale":
        order += ["JNOX LOCK REPLACED STALE", "NATIVE EL0 RETIRED PID 1 0", "JNOX LOCK CLEAN STALE",
                  "NATIVE EL0 RETIRED PID 4 91"]
    else:
        order += ["NATIVE EL0 RETIRED PID 1 1", "JNOX LOCK PRESERVED LIVE",
                  "NATIVE EL0 RETIRED PID 4 91", "NATIVE EL0 RETIRED PID 2 90"]
    positions = [line_position(events, line) for line in order]
    if positions != sorted(positions):
        raise ValueError("guest control stages out of order")
    if mode == "live":
        fatal = events.find(b"Server is already active for display 0")
        if not positions[2] < fatal < positions[3]:
            raise ValueError("missing upstream occupied-display refusal")
    elif b"Fatal server error:" in events or b"Server is already active" in events:
        raise ValueError("stale control reported a server fatal error")
    for banner, digest in zip(BANNERS, receipt["elf_sha256"].values()):
        line_position(events, f"NATIVE EL0 {banner} {digest}")
    for slot in range(5):
        line_position(events, f"NATIVE EL0 ENTERED PID {slot}")


def observe(out, private, mode, receipt, timeout):
    auth, uart = private / "authority", private / "uart"
    subprocess.run([sys.executable, REPO / "examples/native-x11/local_profile.py", "prepare",
                    auth, "--node", "guest-x11"], check=True)
    command = ["qemu-system-aarch64", "-machine", "virt,gic-version=2", "-cpu", "cortex-a72", "-accel", "tcg",
               "-smp", "1", "-m", "128M", "-nodefaults", "-no-reboot", "-display", "none", "-monitor", "none",
               "-serial", "stdio", "-device", "ramfb,id=screen", "-global", "virtio-mmio.force-legacy=false",
               "-device", "virtio-tablet-device", "-fw_cfg", f"name=opt/jnox/xauth-server,file={auth}/server.auth",
               "-fw_cfg", f"name=opt/jnox/xauth-client,file={auth}/client.auth", "-kernel", out / mode / "kernel.elf"]
    expected = {0: 0, 1: 0 if mode == "stale" else 1, 2: 90, 3: 0, 4: 91}
    with uart.open("xb") as output, (private / "qemu.stderr").open("xb") as stderr:
        proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=output, stderr=stderr)
        try:
            end = time.monotonic() + timeout
            requested_quit = False
            while True:
                if uart.stat().st_size > 1024 * 1024:
                    raise ValueError("guest console exceeded limit")
                events = uart.read_bytes()
                if FAULT.search(events) or TRAP.search(events):
                    raise ValueError("guest reported a kernel fault or trap")
                markers = [m[1].decode("ascii") for m in LOCK_LINE.finditer(events)]
                receipt["markers"] = markers
                receipt["occupied_display_refusal"] = b"Server is already active for display 0" in events
                receipt["lock_read_error"] = b"Can't read lock file" in events
                if markers != MARKERS[mode][:len(markers)]:
                    raise ValueError("unexpected guest marker sequence")
                retired, terminal = {}, {}
                for kind, raw_pid, raw_status in LIFECYCLE.findall(events):
                    slot, status = int(raw_pid), int(raw_status)
                    table = retired if kind == b"RETIRED" else terminal
                    if slot in table:
                        raise ValueError("duplicate role exit")
                    table[slot] = status
                receipt.update(retired=retired, exits=terminal)
                if any(expected[i] != code for table in (retired, terminal) for i, code in table.items()):
                    raise ValueError("unexpected role exit")
                if not requested_quit and {1, 2, 4} <= retired.keys():
                    if markers != MARKERS[mode]:
                        raise ValueError("incomplete file checks")
                    check_order(events, mode, receipt)
                    proc.stdin.write(b"q")
                    proc.stdin.flush()
                    requested_quit = True
                if requested_quit and terminal == expected:
                    receipt["completed"] = True
                    return
                if proc.poll() is not None:
                    raise ValueError("QEMU exited early")
                if time.monotonic() >= end:
                    raise TimeoutError("guest observation expired")
                time.sleep(.1)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            proc.stdin.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server_dir", type=Path, help="fresh native server link with the O_NOFOLLOW-capable OS archive")
    parser.add_argument("out", type=Path, help="fresh workload and results directory")
    parser.add_argument("lock", type=Path, help="shared build/guest lock")
    parser.add_argument("--timeout", type=int, default=120, help="host seconds per cold boot")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("timeout must be positive")
    os.umask(0o077)
    out = args.out.resolve()
    out.mkdir()
    with args.lock.open("a") as shared:
        fcntl.flock(shared, fcntl.LOCK_EX)
        images = build(args.server_dir.resolve(), out)
        good = True
        for mode in MARKERS:
            receipt = package(out, mode, images)
            try:
                with tempfile.TemporaryDirectory() as temp:
                    observe(out, Path(temp), mode, receipt, args.timeout)
            except (OSError, subprocess.SubprocessError, ValueError, TimeoutError) as error:
                receipt["error"] = str(error) if type(error) in (ValueError, TimeoutError) else type(error).__name__
                good = False
            save(out / mode / "result.json", receipt)
            print(mode, receipt["completed"], flush=True)
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
