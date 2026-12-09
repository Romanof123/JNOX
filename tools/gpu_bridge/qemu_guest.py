"""Linux-side QEMU launcher. Keep runtime files on the WSL Linux filesystem."""
import argparse
import json
from pathlib import Path
import os
import shutil
import socket
import subprocess
import tempfile
import time


def capture(stage, destination):
    with socket.socket(socket.AF_UNIX) as channel:
        channel.settimeout(10)
        channel.connect(str(stage / "qmp.sock"))
        with channel.makefile("rb") as replies:
            if "QMP" not in json.loads(replies.readline()):
                raise RuntimeError("missing QMP greeting")
            for command in [{"execute": "qmp_capabilities"},
                            {"execute": "screendump", "arguments": {"filename": "frame.ppm"}}]:
                channel.sendall(json.dumps(command).encode() + b"\n")
                reply = json.loads(replies.readline())
                while "event" in reply:
                    reply = json.loads(replies.readline())
                if "return" not in reply:
                    raise RuntimeError(f"QMP capture failed: {reply}")
    temporary = destination.with_suffix(".part")
    shutil.copyfile(stage / "frame.ppm", temporary)
    temporary.replace(destination)


def run_with_display(argv, stage, env, destination):
    argv += ["-device", "VGA", "-qmp", "unix:qmp.sock,server=on,wait=off"]
    console = stage / "console.uart"
    deadline = time.monotonic() + 180
    with subprocess.Popen(argv, cwd=stage, env=env) as proc:
        try:
            while proc.poll() is None:
                if time.monotonic() > deadline:
                    raise TimeoutError("guest did not present a frame")
                if console.exists() and b"GPU FRAME READY\n" in console.read_bytes():
                    capture(stage, destination)
                    return proc.wait(timeout=15)
                time.sleep(.04)
            return proc.returncode
        finally:
            if proc.poll() is None:
                proc.kill()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screen", type=Path)
    for name in ("kernel", "rust", "c", "uart", "qemu_root"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="jnox-gpu-") as path:
        stage = Path(path)
        for src, dest in [(args.kernel, "kernel.elf"), (args.rust, "rust.elf"), (args.c, "c.elf")]:
            shutil.copyfile(src, stage / dest)
        argv = [str(args.qemu_root / "bin/qemu-system-x86_64"), "-L", str(args.qemu_root / "share/seabios"),
                "-machine", "pc,accel=tcg", "-cpu", "qemu64", "-smp", "1", "-m", "64M",
                "-nodefaults", "-display", "none", "-monitor", "none", "-no-reboot",
                "-serial", "file:console.uart", "-serial", "stdio",
                "-device", "isa-debug-exit,iobase=0xf4,iosize=0x04", "-kernel", "kernel.elf",
                "-initrd", "rust.elf,c.elf"]
        env = dict(os.environ, QEMU_MODULE_DIR=str(args.qemu_root / "lib/x86_64-linux-gnu/qemu"))
        try:
            if args.screen:
                return run_with_display(argv, stage, env, args.screen)
            return subprocess.run(argv, cwd=stage, env=env, timeout=180).returncode
        finally:
            if (stage / "console.uart").exists():
                shutil.copyfile(stage / "console.uart", args.uart)


if __name__ == "__main__":
    raise SystemExit(main())
