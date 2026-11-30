#!/usr/bin/env python3
"""Package the ordinary JNOX Rust argv sensor and EL1 kernel for both boot paths."""
import argparse
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from build_native_el0 import sha256
from build_task_policy import kernel_loads

APP = "examples/native-argv-rust/Cargo.toml"
ARGS = ["sum", "240", "256", "jnox-el2"]


def package(out):
    if out.exists():
        raise ValueError(f"guest output already exists: {out}")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".jnox-guest-", dir=out.parent) as temp:
        work = Path(temp)
        stage = work / "package"
        stage.mkdir()
        app = stage / "app.elf"
        native = stage / "native"
        env = dict(os.environ, CARGO_BUILD_JOBS="1", CARGO_TARGET_DIR=str(work / "app-target"))
        subprocess.run(["sh", "sdk/native-aarch64/build-rust.sh", APP, str(app)],
                       cwd=ROOT, env=env, check=True)
        command = [sys.executable, "tools/build_native_el0.py", "--board", "virt",
                   "--out", str(native), "--elf", str(app)]
        for arg in ARGS:
            command.extend(["--arg", arg])
        try:
            subprocess.run(command, cwd=ROOT, env=env, check=True)
        except subprocess.CalledProcessError:
            log = native / "build.log"
            if log.exists():
                print(log.read_text(encoding="utf-8", errors="replace")[-8000:], file=sys.stderr)
            raise

        kernel = stage / "kernel.elf"
        shutil.copyfile(native / "kernel.elf", kernel)
        manifest = json.loads((native / "manifest.json").read_text(encoding="utf-8"))
        app_sha, kernel_sha = sha256(app), sha256(kernel)
        if app_sha != manifest["user_elf_sha256"] or kernel_sha != manifest["kernel_elf_sha256"]:
            raise ValueError("native package and guest artifact digests disagree")
        argv = ["/bin/app", *ARGS]
        if len(manifest["slots"]) != 1 or manifest["slots"][0]["argv"] != argv:
            raise ValueError("native package did not select the expected sensor arguments")
        loads = kernel_loads(kernel)
        with kernel.open("rb") as image:
            image.seek(24)
            entry, = struct.unpack("<Q", image.read(8))
        receipt = dict(format=1, board="virt", application=APP, argv=argv,
                       app_sha256=app_sha, kernel_sha256=kernel_sha, entry_ipa=entry,
                       kernel_loads=loads, expected_exit=43, expected_sum=3960, expected_yields=4)
        (stage / "guest.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        stage.rename(out)
    print(f"guest kernel {kernel_sha}  {out / 'kernel.elf'}")
    print(f"guest app    {app_sha}  {out / 'app.elf'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="new output directory")
    try:
        package(parser.parse_args().out.resolve())
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"guest packaging failed: {error}\n")
