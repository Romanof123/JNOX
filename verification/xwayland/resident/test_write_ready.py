"""Run a host readiness regression against a selected Xwayland source checkout."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("screen", type=Path, help="path to the build's hw/xwayland/xwayland-screen.c")
    parser.add_argument("--cc", default="cc", help="host C compiler")
    args = parser.parse_args()
    source = args.screen.read_bytes()
    start = b"\nstatic void\nxwl_read_events ("
    end = b"\nstatic void\nwakeup_handler("
    if source.count(start) != 1 or source.count(end) != 1:
        parser.error("the expected Xwayland source boundaries are missing or ambiguous")
    first, last = source.index(start), source.index(end)
    if first >= last:
        parser.error("the expected Xwayland source boundaries are out of order")
    fixture = Path(__file__).with_name("write_ready.c")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "screen-dispatch.inc").write_bytes(source[first:last] + b"\n")
        binary = work / "write-ready"
        subprocess.run([args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-parameter", "-I", str(work), str(fixture),
                        "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True)
    print("xwayland-screen.c SHA-256", hashlib.sha256(source).hexdigest())


if __name__ == "__main__":
    main()
