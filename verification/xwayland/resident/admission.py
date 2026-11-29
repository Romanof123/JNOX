"""Build and run one selected diagnostic six-process admission boot under the PM serial lock."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
repo = here.parents[2]
sys.path.insert(0, str(repo / "examples/native-xwayland-shm"))
from tmpfs_boot import boot, sha256, write_json

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("out", type=Path, help="fresh output directory")
p.add_argument("selection", choices=("armed", "unarmed", "exhausted"))
args = p.parse_args()
out = args.out.resolve()
out.mkdir()
env = dict(os.environ, CARGO_BUILD_JOBS="1", CARGO_NET_OFFLINE="true", CARGO_TARGET_DIR=str(out / "target"))


def run(*cmd):
    subprocess.run(cmd, cwd=repo, env=env, check=True)


app, broker, package = out / "app.elf", out / "broker.elf", out / "package"
exhausted = args.selection == "exhausted"
armed = args.selection != "unarmed"
run("sh", "sdk/native-aarch64/build.sh", "--local-socket", here / "admission.c", app)
run("sh", "sdk/native-aarch64/build-rust.sh", "--features", "xwayland-standby", "services/socket/Cargo.toml", broker)
run(sys.executable, "tools/build_native_el0.py", "--board", "virt", "--policy", "fifo", "--xwayland-standby",
    "--display-service", "0", "--socket-service", "3", "--shared-fd", "--tmpfs", "1:rw", "--tmpfs-x11-dir", "1",
    "--elf", app, "--priority", "8", "--peer-elf", app, "--peer-priority", "6",
    *(("--peer-arg", "exhausted") if exhausted else ()),
    "--peer-elf", app, "--peer-priority", "8", "--peer-elf", broker, "--peer-priority", "10",
    "--peer-elf", app, "--peer-priority", "7", "--peer4-arg", args.selection,
    "--peer-elf", app, "--peer-priority", "9", "--ipc-route", "0:3", "--ipc-route", "1:3",
    "--ipc-route", "2:3", "--ipc-route", "4:3", "--ipc-route", "5:3", "--out", package)
manifest = json.loads((package / "manifest.json").read_text())
kernel = package / "kernel.elf"
digest = sha256(kernel)
if digest != manifest["kernel_elf_sha256"]:
    raise ValueError("kernel identity changed before boot")
expected = {0: 90, 1: 91, 2: 92, 3: 0, 4: 97 if exhausted else 94}
if armed:
    expected[5] = 96 if exhausted else 95
qemu = shutil.which("qemu-system-aarch64")
if not qemu:
    raise SystemExit("qemu-system-aarch64 is required")
with tempfile.TemporaryDirectory() as private:
    fixtures = []
    for role, value in (("server", b"S"), ("client", b"CC")):
        resource = Path(private) / role
        resource.write_bytes(value)
        fixtures.append(("opt/jnox/xauth-" + role, resource))
    exits = boot(qemu, kernel, out / "boot", expected, True, () if armed else (5,), fixtures)
raw = (out / "boot/uart.bin").read_bytes()
roots = [(int(slot), int(root)) for slot, root in re.findall(rb"(?m)^NATIVE EL0 ENTRY_TTBR PID (\d+) (\d+)\r?$", raw)]
expected_roots = [(s["slot"], s["expected_ttbr0_el1"]) for s in manifest["slots"] if s["slot"] in expected]
if sorted(roots) != expected_roots:
    raise ValueError("entered role TTBR0/ASID disagrees with linked package identities")
events = re.findall(rb"(?m)^NATIVE EL0 (ENTERED|RETIRED|X11_ADMITTED) PID (\d+)(?: -?\d+)?\r?$", raw)
retired = events.index((b"RETIRED", b"1"))
restore = (b"ENTERED", b"5")
admission = (b"X11_ADMITTED", b"5")
if (events.count(restore) != int(armed) or events.count(admission) != int(armed)
        or armed and not retired < events.index(admission) < events.index(restore)):
    raise ValueError("incorrect primary retirement, admission or successor entry order")
if exhausted:
    end = (b"RETIRED", b"5")
    if events.count(end) != 1 or events.index(end) <= events.index(restore):
        raise ValueError("successor must enter once and retire once")
for slot in (b"0", b"2", b"3", b"4"):
    if events.count((b"ENTERED", slot)) != 1 or not events.index((b"ENTERED", slot)) < retired < events.index((b"RETIRED", slot)):
        raise ValueError(f"original role {slot!r} did not survive primary retirement")
    if exhausted and events.index((b"RETIRED", slot)) <= events.index(end):
        raise ValueError(f"original role {slot!r} did not survive successor retirement")
if sha256(kernel) != digest:
    raise ValueError("kernel identity changed during boot")
result = {"selection": args.selection, "kernel_sha256": digest, "exits": exits,
           "successor_entries": events.count(restore), "broker_grants": events.count(admission),
           "entered_ttbr0": dict(roots)}
if exhausted:
    result["successor_retirements"] = events.count(end)
    result["rearm_result_checked_by_slot4"] = "ESTALE"
write_json(out / "result.json", result)
