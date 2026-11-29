"""Replay the three writable-device / protected-file boots from a fresh twelve-boot run."""
import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from FATtools import Volume

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("gate", type=Path, help="completed three-format verify_writes.py output")
parser.add_argument("output", type=Path, help="new private directory for three permission boots")
args = parser.parse_args()
if not __debug__:
    parser.error("run with Python assertions enabled")
os.umask(0o077)
gate, output = args.gate.resolve(), args.output.resolve()
source_root = Path.cwd()
sys.path.insert(0, str(source_root / "verification/native-media"))
from verify_writes import write_stats, request, writable_device, private_copy, digest
from fixtures import run, FORMATS

gate_result = json.loads((gate / "result.json").read_text())
assert set(gate_result["formats"]) == set(FORMATS)
assert (
    next(iter(gate_result["formats"].values()))["write"]["external_files"]["/DOCS/HELLO.BIN"]["length"]
    == 11917
)
output.mkdir(mode=0o700)
app = output / "app"
(app / "src").mkdir(parents=True)
shutil.copyfile(Path(__file__).with_name("attribute_probe.rs"), app / "src/main.rs")
manifest = (source_root / "examples/native-media-fs/Cargo.toml").read_text()
manifest = manifest.replace("jnox-native-media-app", "orchid-attribute-probe")
manifest = manifest.replace(
    '"../../sdk/native-aarch64/rust"', json.dumps(str(source_root / "sdk/native-aarch64/rust"))
)
(app / "Cargo.toml").write_text(manifest)
env = dict(
    os.environ, CARGO_NET_OFFLINE="true", CARGO_TARGET_DIR=str(output / "attr-cargo"), CARGO_BUILD_JOBS="1"
)
run("sh", "sdk/native-aarch64/build-rust.sh", app / "Cargo.toml", output / "app.elf", env=env)

for fmt in FORMATS:
    case = output / fmt
    case.mkdir()
    disk = case / "disk.raw"
    private_copy(gate / fmt / (fmt + ".raw"), disk)
    if fmt == "fat32":
        run("mattrib", "-i", disk, "+r", "::/DOCS/HELLO.BIN")
        run("mattrib", "-i", disk, "::/DOCS/HELLO.BIN")
        run("fsck.fat", "-n", disk)
    elif fmt == "exfat":
        volume = Volume.vopen(str(disk), "r+b", what="volume")
        docs = volume.opendir("DOCS")
        docs.attrib("HELLO.BIN", ("+R",))
        Volume.vclose(volume)
        volume = Volume.vopen(str(disk), "rb", what="volume")
        assert volume.opendir("DOCS").find("HELLO.BIN").wFileAttributes & 1
        Volume.vclose(volume)
        run("fsck.exfat", "-n", disk)
    else:
        run("debugfs", "-w", "-R", "set_inode_field /DOCS/HELLO.BIN mode 0100444", disk)
        run("debugfs", "-R", "stat /DOCS/HELLO.BIN", disk)
        run("e2fsck", "-fn", disk)
    before = digest(disk)
    run(
        sys.executable,
        "tools/build_native_el0.py",
        "--board",
        "virt",
        "--policy",
        "fifo",
        "--elf",
        output / "app.elf",
        "--arg",
        "attr",
        "--priority",
        "7",
        "--peer-elf",
        gate / "service.elf",
        "--peer-arg",
        "rw-" + fmt,
        "--peer-priority",
        "6",
        "--ipc-route",
        "0:1",
        "--block-write-owner",
        "1",
        "--console-write",
        "0",
        "--out",
        case / "pkg",
    )
    kernel = case / "pkg/kernel.elf"
    uart = case / "uart.bin"
    with tempfile.TemporaryDirectory() as tmp:
        endpoint = Path(tmp) / "qmp"
        args = [
            "qemu-system-aarch64",
            "-machine",
            "virt,gic-version=2",
            "-cpu",
            "cortex-a72",
            "-smp",
            "1",
            "-accel",
            "tcg",
            "-m",
            "128M",
            "-nodefaults",
            "-display",
            "none",
            "-monitor",
            "none",
            "-no-reboot",
            "-serial",
            "file:" + str(uart),
            "-S",
            "-qmp",
            f"unix:{endpoint},server=on,wait=off",
            "-kernel",
            kernel,
            *writable_device(disk, flush=True),
        ]
        with (case / "stderr.txt").open("xb") as err:
            proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=err)
        try:
            limit = time.monotonic() + 75
            while not endpoint.exists() and time.monotonic() < limit and proc.poll() is None:
                time.sleep(0.02)
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(10)
                sock.connect(str(endpoint))
                with sock.makefile("rwb", buffering=0) as stream:
                    assert "QMP" in json.loads(stream.readline())
                    request(stream, "qmp_capabilities")
                    assert not any(write_stats(stream).values())
                    request(stream, "cont")
                    data = b""
                    while time.monotonic() < limit and proc.poll() is None:
                        data = uart.read_bytes() if uart.exists() else b""
                        if any(row.startswith(b"IV ATTR ") for row in data.split(b"\n")[:-1]):
                            break
                        time.sleep(0.02)
                    assert b"IV ATTR EACCES READBACK PASS" in data.splitlines(), data[-180:]
                    stats = write_stats(stream)
                    assert stats["rd_operations"] > 0 and not any(
                        v for k, v in stats.items() if k != "rd_operations"
                    )
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=10)
    assert digest(disk) == before
    receipt = {
        "disk_sha256_before_and_after": before,
        "qmp": stats,
        "kernel_sha256": digest(kernel),
        "uart_sha256": digest(uart),
        "record": "IV ATTR EACCES READBACK PASS",
    }
    (case / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(fmt, receipt["record"], stats)
