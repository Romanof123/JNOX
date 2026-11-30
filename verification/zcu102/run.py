"""Capture one native ZCU102 policy boot or replay its saved UART."""
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from verify import CASES, audit_package, replay, sha


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def capture(package, folder, emulator, timeout, clock):
    # Cadence UART can write one byte at a time. Let QEMU write to local
    # tmpfs on Linux, then archive the unchanged bytes after QEMU stops.
    shm = Path("/dev/shm")
    backing = shm if sys.platform.startswith("linux") and os.access(shm, os.W_OK | os.X_OK) else None
    with tempfile.TemporaryDirectory(prefix="jnox-zcu102-uart-", dir=backing) as local:
        uart = Path(local) / "uart.bin"
        uart.touch()
        try:
            capture_to_uart(package, folder, emulator, timeout, clock, uart)
        finally:
            shutil.copyfile(uart, folder / "uart.bin")


def capture_to_uart(package, folder, emulator, timeout, clock, uart):
    qemu = Path(shutil.which(emulator) or emulator).resolve(strict=True)
    command = [str(qemu), "-M", "xlnx-zcu102,secure=off,virtualization=off",
               "-smp", "4", "-accel", "tcg,thread=single", "-m", "2G", "-display", "none",
               "-monitor", "none", "-serial", "file:" + str(uart), "-nic", "none", "-no-reboot",
               "-device", "loader,file=" + str(package / "kernel.elf") + ",cpu-num=0"]
    if clock == "instruction":
        command.extend(["-icount", "shift=0,align=off,sleep=off"])
    environment = dict(os.environ, QEMU_AUDIO_DRV="none")
    version = subprocess.check_output([str(qemu), "--version"], timeout=10, text=True).splitlines()[0]
    save(folder / "launch.json", {"argv": command, "version": version, "clock": clock,
                                  "environment": {"QEMU_AUDIO_DRV": environment["QEMU_AUDIO_DRV"]},
                                  "uart": {"live_path": str(uart), "archived_as": "uart.bin"},
                                  "emulator_sha256": sha(qemu.read_bytes()), "timeout_seconds": timeout})
    with (folder / "qemu.stdout").open("wb") as stdout, (folder / "qemu.stderr").open("wb") as stderr:
        proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
                                env=environment)
        try:
            until = time.monotonic() + timeout
            while time.monotonic() < until:
                if uart.exists():
                    if uart.stat().st_size > 2 << 20:
                        raise ValueError("UART exceeds 2 MiB")
                    data = uart.read_bytes()
                    if b"JNOX POLICY KERNEL ERROR" in data:
                        raise ValueError("guest emitted a task-policy error")
                    if data.endswith((b"JNOX POLICY DONE\n", b"JNOX POLICY DONE\r\n")):
                        return
                if proc.poll() is not None:
                    raise ValueError(f"QEMU exited {proc.returncode} before policy DONE")
                time.sleep(0.02)
            raise TimeoutError(f"no policy DONE after {timeout:g}s")
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--case", choices=CASES, required=True)
    p.add_argument("--package", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True, help="new output directory")
    p.add_argument("--qemu", default="qemu-system-aarch64")
    p.add_argument("--timeout", type=float, default=30)
    p.add_argument("--clock", choices=("default", "instruction"), default="default",
                   help="QEMU virtual clock for live capture; instruction mode pins -icount shift=0")
    p.add_argument("--uart", type=Path, help="offline replay of a previously captured UART")
    args = p.parse_args()
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        p.error("timeout must be positive and finite")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    uart = out / "uart.bin"
    result = {"case": args.case, "pass": False, "mode": "replay" if args.uart else "capture"}
    try:
        pkg = args.package.resolve(strict=True)
        result["inputs"] = audit_package(args.case, pkg)
        if args.uart:
            shutil.copyfile(args.uart, uart)
        else:
            capture(pkg, out, args.qemu, args.timeout, args.clock)
        result.update(replay(args.case, uart.read_bytes()))
        result["pass"] = True
    except (OSError, ValueError, KeyError, IndexError, TimeoutError, subprocess.SubprocessError) as error:
        result["error"] = str(error)
    finally:
        if uart.exists():
            result["uart_sha256"] = sha(uart.read_bytes())
        save(out / "result.json", result)
    print(f"{args.case}: {'PASS' if result['pass'] else 'FAIL'} ({out / 'result.json'})")
    if not result["pass"]:
        print(result["error"], file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
