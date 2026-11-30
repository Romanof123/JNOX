"""Build and inspect the pinned Linux ZCU102 Rev 1.0 device tree offline."""

import hashlib
import json
from pathlib import Path
import subprocess
import tempfile


def main():
    board = Path(__file__).absolute().parent
    linux = board / "linux"
    lock = json.loads((board / "upstream.json").read_text(encoding="utf-8"))
    for path, expected in lock["sha256"].items():
        if hashlib.sha256((linux / path).read_bytes()).hexdigest() != expected:
            raise SystemExit(f"Upstream SHA-256 mismatch for {path}")

    entry = linux / lock["entry"]
    source = subprocess.check_output([
        "cpp", "-nostdinc", "-undef", "-D__DTS__", "-x", "assembler-with-cpp",
        "-P", "-I", str(linux / "include"), str(entry),
    ])
    build = board / "build"
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build) as tmp:
        dtb = Path(tmp) / entry.with_suffix(".dtb").name
        subprocess.run(["dtc", "-I", "dts", "-O", "dtb", "-o", str(dtb), "-"],
                       input=source, check=True)

        # Read the flattened output to exercise board overrides and expanded binding macros.
        uart = "/axi/serial@ff000000"
        gic = "/axi/interrupt-controller@f9010000"
        properties = [
            ("s", "/", "model", "ZynqMP ZCU102 Rev1.0"),
            ("s", "/chosen", "stdout-path", "serial0:115200n8"),
            ("s", "/aliases", "serial0", uart),
            ("s", uart, "status", "okay"),
            ("x", uart, "reg", "0 ff000000 0 1000"),
            ("x", uart, "interrupts", "0 15 4"),
            ("s", gic, "compatible", "arm,gic-400"),
            ("x", gic, "reg", "0 f9010000 0 10000 0 f9020000 0 20000 "
                               "0 f9040000 0 20000 0 f9060000 0 20000"),
            ("s", "/timer", "compatible", "arm,armv8-timer"),
            ("x", "/timer", "interrupts", "1 d f08 1 e f08 1 b f08 1 a f08"),
        ]
        for fmt, node, prop, expected in properties:
            value = subprocess.check_output(["fdtget", "-t", fmt, str(dtb), node, prop],
                                            text=True).strip()
            if value != expected:
                raise SystemExit(f"{node} {prop}: observed {value!r}, expected {expected!r}")
            print(f"{node} {prop}: {value}")
        output = build / dtb.name
        dtb.replace(output)
    print(f"{hashlib.sha256(output.read_bytes()).hexdigest()}  {output}")


if __name__ == "__main__":
    main()
