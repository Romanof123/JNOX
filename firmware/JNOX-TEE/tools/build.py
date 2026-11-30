"""Build the standalone secure payload and extract its flash image."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).absolute().parents[1]
TARGET = "aarch64-unknown-none"


def main():
    os.chdir(ROOT)
    out = ROOT / "target" / TARGET / "release"
    subprocess.run([
        "cargo", "rustc", "--locked", "--offline", "--release", "--target", TARGET,
        "--target-dir", str(ROOT / "target"), "--bin", "jnox-tee", "--",
        "-C", f"link-arg=-Map={out / 'jnox-tee.map'}",
    ], check=True)

    sysroot = subprocess.check_output(["rustc", "--print", "sysroot"], text=True).strip()
    host = subprocess.check_output(["rustc", "-vV"], text=True).split("host: ")[1].splitlines()[0]
    bindir = Path(sysroot) / "lib" / "rustlib" / host / "bin"
    objcopy = (shutil.which("rust-objcopy", path=str(bindir)) or shutil.which("llvm-objcopy")
               or shutil.which("aarch64-linux-gnu-objcopy"))
    if objcopy is None:
        raise SystemExit("Install llvm-objcopy or aarch64-linux-gnu-objcopy to extract the flash image")
    image = out / "jnox-tee.bin"
    subprocess.run([objcopy, "-O", "binary", str(out / "jnox-tee"), str(image)], check=True)
    print(f"{hashlib.sha256(image.read_bytes()).hexdigest()}  {image}")


if __name__ == "__main__":
    main()
