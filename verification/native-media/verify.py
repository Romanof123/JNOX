"""Build a native media reader and compare real guest files on three standard volumes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time

from fixtures import FORMATS, corrupt_copy, digest, populate

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "verification/native-block"))
from run import block_arguments, write_json


def prepare(out, seed, user_payload, root_payload):
    source = out / "input"
    (source / "DOCS").mkdir(parents=True)
    if user_payload:
        from write_runner import open_regular
        with open_regular(user_payload) as f:
            data = f.read(1024 * 1024 + 1)
    else:
        data = hashlib.shake_256(b"JNOX media reference file\0" + seed).digest(8579)
    if not 4096 < len(data) <= 1024 * 1024:
        raise ValueError("acceptance payload must span a 4-KiB cluster and fit in 1 MiB")
    if root_payload:
        from write_runner import open_regular
        with open_regular(root_payload) as f:
            root_data = f.read(513)
    else:
        root_data = hashlib.shake_256(b"JNOX media root file\0" + seed).digest(43)
    if not 1 <= len(root_data) <= 512:
        raise ValueError("root file fixture must contain 1..512 bytes")
    (source / "DOCS/HELLO.BIN").write_bytes(data)
    (source / "ROOT.BIN").write_bytes(root_data)
    (source / "EMPTY.BIN").touch()
    return source, data, root_data


def build(out, fmt, app_mode, env):
    target = out / f"package-{fmt}-{app_mode}"
    subprocess.run([sys.executable, "tools/build_native_el0.py", "--board", "virt", "--policy", "fifo",
                    "--elf", out / "client.elf", "--arg", app_mode, "--priority", "7",
                    "--peer-elf", out / "service.elf", "--peer-arg", fmt, "--peer-priority", "6",
                    "--ipc-route", "0:1", "--block-read-owner", "1", "--console-write", "0",
                    "--out", target], env=env, cwd=ROOT, check=True)
    return target / "kernel.elf"


def decode_data(rows, tag, expected):
    received = bytearray()
    for row in rows:
        m = re.fullmatch(tag + r" (\d+) ((?:[a-f0-9]{2}){1,32})", row)
        if not m or int(m.group(1)) != len(received):
            raise ValueError(f"invalid guest readback sequence {row!r}")
        received.extend(bytes.fromhex(m.group(2)))
    if received != expected:
        raise ValueError("guest file contents differ from independently provisioned input")
    return bytes(received)


def check_lines(rows, mode, data, root_data):
    if mode == "reject":
        if rows != ["MEDIA RAW -13", "MEDIA ERROR -74", "MEDIA COMPLETE 120"]:
            raise ValueError(f"damaged image: unexpected client output {rows}")
        return b""
    begin = ["MEDIA RAW -13", "MEDIA WRITE -30", "MEDIA MISSING -2", "MEDIA TRAVERSAL -22",
             "MEDIA EMPTY 0 0", f"MEDIA ROOT {len(root_data)}"]
    end = [f"MEDIA EOF {len(data)} 0", "MEDIA COMPLETE 120"]
    if rows[:len(begin)] != begin or rows[-len(end):] != end:
        raise ValueError(f"unexpected guest status: {rows[:len(begin)]} ... {rows[-len(end):]}")
    split = rows.index(f"MEDIA FILE {len(data)}", len(begin))
    decode_data(rows[len(begin):split], "MEDIA ROOTDATA", root_data)
    return decode_data(rows[split+1:-len(end)], "MEDIA DATA", data)


def boot(out, qemu, kernel, image, mode, data, root_data):
    from qemu_capture import request
    out.mkdir()
    uart = out / "uart.bin"
    before = digest(image)
    with tempfile.TemporaryDirectory(prefix="jnox-media-qmp-") as tmp:
        sock = Path(tmp) / "qmp"
        args = [qemu, "-machine", "virt,gic-version=2", "-cpu", "cortex-a72", "-smp", "1",
                "-accel", "tcg", "-m", "128M", "-nodefaults", "-display", "none", "-monitor", "none",
                "-no-reboot", "-serial", "file:" + str(uart), "-S", "-qmp", f"unix:{sock},server=on,wait=off",
                "-kernel", kernel, *block_arguments(image, True)]
        write_json(out / "launch.json", list(map(str, args)))
        with (out / "stderr.txt").open("xb") as err:
            proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=err)
            try:
                deadline = time.monotonic() + 120
                while not sock.exists() and proc.poll() is None and time.monotonic() < deadline:
                    time.sleep(.01)
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as channel:
                    channel.settimeout(10)
                    channel.connect(str(sock))
                    with channel.makefile("rwb", buffering=0) as stream:
                        if "QMP" not in json.loads(stream.readline()):
                            raise ValueError("expected QMP greeting")
                        request(stream, "qmp_capabilities")
                        request(stream, "cont")
                        terminal = b"MEDIA COMPLETE 120"
                        while time.monotonic() < deadline and proc.poll() is None:
                            raw = uart.read_bytes() if uart.exists() else b""
                            lines = [line.rstrip(b"\r") for line in raw.split(b"\n")[:-1]]
                            if any(line.startswith((b"MEDIA UNEXPECTED", b"NATIVE EL0 FAULT", b"NATIVE EL0 FAIL"))
                                   for line in lines):
                                raise ValueError(f"{image.name}: guest failure: {lines[-4:]}")
                            if terminal in lines:
                                break
                            time.sleep(.02)
                        else:
                            raise TimeoutError(f"{out.name}: client did not reach its completion marker")
                        rows = [line.decode("ascii") for line in lines if line.startswith(b"MEDIA ")]
                        observed = check_lines(rows, mode, data, root_data)
                        nodes = request(stream, "query-blockstats")
                        if len(nodes) != 1 or nodes[0].get("node-name") != "test-disk":
                            raise ValueError("unexpected block device")
                        counts = {k: nodes[0]["stats"][k] for k in ("rd_operations", "rd_bytes", "wr_operations",
                                  "wr_bytes", "flush_operations", "failed_rd_operations", "failed_wr_operations")}
                        if counts["rd_operations"] < 1 or counts["rd_bytes"] < 512 or any(counts[k] for k in
                                ("wr_operations", "wr_bytes", "flush_operations", "failed_rd_operations", "failed_wr_operations")):
                            raise ValueError(f"unexpected live disk counters: {counts}")
                if mode == "read":
                    (out / "guest-readback.bin").write_bytes(observed)
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=10)
    after = digest(image)
    if before != after:
        raise ValueError("complete input image changed")
    receipt = {"kernel_sha256": digest(kernel), "uart_sha256": digest(uart), "mode": mode,
               "image_sha256_before": before, "image_sha256_after": after, "qmp": counts,
               "readback_bytes": len(observed), "readback_sha256": hashlib.sha256(observed).hexdigest(),
               "root_readback_sha256": hashlib.sha256(root_data).hexdigest() if mode == "read" else None,
               "status_rows": [row for row in rows if not row.startswith(("MEDIA DATA ", "MEDIA ROOTDATA "))]}
    write_json(out / "receipt.json", receipt)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="new private output directory")
    parser.add_argument("--seed", help="hex seed for an independent binary fixture")
    parser.add_argument("--payload", type=Path, help="custom 4,097-byte to 1-MiB regular input")
    parser.add_argument("--root-payload", type=Path, help="custom 1..512 byte root file")
    parser.add_argument("--format", choices=FORMATS, help="test one format (default all)")
    parser.add_argument("--fixtures-only", action="store_true", help="exercise host interoperability only")
    opts = parser.parse_args()
    os.umask(0o077)
    out = opts.out.resolve()
    out.mkdir(mode=0o700)
    seed = bytes.fromhex(opts.seed) if opts.seed else secrets.token_bytes(16)
    source, data, root_data = prepare(out, seed, opts.payload, opts.root_payload)
    fixtures = {}
    result = {"source": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
              "seed_hex": seed.hex(), "payload_bytes": len(data), "payload_sha256": hashlib.sha256(data).hexdigest(),
              "root_bytes": len(root_data), "root_sha256": hashlib.sha256(root_data).hexdigest(),
              "formats": {}}
    for fmt in ((opts.format,) if opts.format else FORMATS):
        image, receipt = populate(out / fmt, fmt, source)
        fixtures[fmt] = image
        result["formats"][fmt] = receipt
    write_json(out / "fixture.json", result)
    if opts.fixtures_only:
        return
    qemu = shutil.which("qemu-system-aarch64")
    if not qemu:
        parser.error("qemu-system-aarch64 is required")
    result["qemu"] = subprocess.check_output([qemu, "--version"], text=True).splitlines()[0]
    env = dict(os.environ, CARGO_BUILD_JOBS="1", CARGO_NET_OFFLINE="true",
               CARGO_TARGET_DIR=str(out / "cargo"))
    for name, manifest in (("client", "examples/native-media-fs"), ("service", "services/media-fs")):
        subprocess.run(["sh", "sdk/native-aarch64/build-rust.sh", manifest + "/Cargo.toml", out / (name + ".elf")],
                       env=env, cwd=ROOT, check=True)
    for fmt, image in fixtures.items():
        directory = out / fmt
        receipt = result["formats"][fmt]
        receipt["read"] = boot(directory / "positive", qemu, build(out, fmt, "read", env), image, "read", data, root_data)
        damaged = directory / "damaged.raw"
        corrupt_copy(image, damaged, fmt)
        receipt["reject"] = boot(directory / "rejected", qemu, build(out, fmt, "reject", env), damaged, "reject", data, root_data)
    write_json(out / "result.json", result)
    print(f"{len(fixtures)} standard volume(s) and matching damaged controls passed with full binary readback.")


if __name__ == "__main__":
    main()
