"""Linux-side QEMU launcher. Keep runtime files on the WSL Linux filesystem."""
import argparse
from pathlib import Path
import os
import shutil
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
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
            return subprocess.run(argv, cwd=stage, env=env, timeout=180).returncode
        finally:
            if (stage / "console.uart").exists():
                shutil.copyfile(stage / "console.uart", args.uart)


if __name__ == "__main__":
    raise SystemExit(main())
