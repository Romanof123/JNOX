"""Build the existing native examples and three board-specific policy kernels."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EXAMPLE = ROOT / "examples/native-task-policy"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="new scratch directory")
    parser.add_argument("--apps", type=Path, help="reuse examples/native-task-policy/build.sh output")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    apps = args.apps.resolve() if args.apps else out / "apps"
    if not args.apps:
        subprocess.run(["sh", EXAMPLE / "build.sh", apps], cwd=ROOT, check=True, timeout=600)
    fixture = out / "omission-input"
    fixture.mkdir()
    subprocess.run(["sh", ROOT / "sdk/native-aarch64/build.sh", HERE / "omission.c",
                    fixture / "omission.elf"], cwd=ROOT, check=True, timeout=120)
    shutil.copyfile(apps / "heartbeat.elf", fixture / "heartbeat.elf")
    shutil.copyfile(HERE / "omission.txt", fixture / "omission.txt")
    policies = {"monitored": apps / "policy.txt", "unmonitored": apps / "unmonitored.txt",
                "omission": fixture / "omission.txt"}
    for name, policy in policies.items():
        subprocess.run([sys.executable, ROOT / "tools/build_native_el0.py", "--board", "zcu102",
                        "--task-policy", policy, "--out", out / name],
                       cwd=ROOT, check=True, timeout=650)


if __name__ == "__main__":
    main()
