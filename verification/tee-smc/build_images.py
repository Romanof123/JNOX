"""Build the five #509 executables serially and assemble a secure QEMU flash image."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

from pack_flash import pack


TARGET = "aarch64-unknown-none"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernel", required=True, type=Path, help="JNOX repository root")
    parser.add_argument("--monitor", required=True, type=Path, help="EL3 monitor crate")
    parser.add_argument("--tee", required=True, type=Path, help="secure EL1 crate")
    parser.add_argument("--out", required=True, type=Path, help="fresh output directory")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    env = {k: v for k, v in os.environ.items() if not k.startswith("JNOX_")}
    env["RUSTUP_TOOLCHAIN"] = "1.95.0"
    kernel = args.kernel / "kernel"
    builds = [
        (args.monitor, "jnox-monitor", "monitor.elf", None),
        (args.tee, "jnox-tee", "tee.elf", None),
        (kernel, "jnox-kernel", "default.elf", None),
        (kernel, "jnox-kernel", "ordinary.elf", "tee-probe"),
        (kernel, "jnox-kernel", "diagnostic.elf", "tee-probe-diagnostic"),
    ]
    for root, binary, image, feature in builds:
        target_dir = out / "target" / binary
        command = ["cargo", "build", "--locked", "--offline", "--release", "-j", "1",
                   "--target", TARGET, "--target-dir", str(target_dir), "--bin", binary]
        if feature:
            command.extend(["--features", feature])
        subprocess.run(command, cwd=root, env=env, check=True)
        shutil.copyfile(target_dir / TARGET / "release" / binary, out / image)
    (out / "combined.bin").write_bytes(pack(out / "monitor.elf", out / "tee.elf"))
    files = [row[2] for row in builds] + ["combined.bin"]
    hashes = {name: hashlib.sha256((out / name).read_bytes()).hexdigest() for name in files}
    (out / "sha256.json").write_text(json.dumps(hashes, indent=2) + "\n", encoding="utf-8")
    print(out / "sha256.json")


if __name__ == "__main__":
    main()
