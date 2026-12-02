"""Build and run the two-process native FIFO availability case, or replay a capture."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "examples/native-xwayland-shm"))
from tmpfs_boot import boot, sha256, write_json

EVENTS = ("virtio_blk_handle_read", "virtio_blk_handle_write",
          "virtio_blk_rw_complete", "virtio_blk_req_complete")
NORMAL = bytes(512) + bytes(range(256)) * 2
SLOW_NS = 280_000_000
CASES = ("normal", "slow")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read_json(path):
    return json.loads(path.read_bytes())


def parse_rows(lines, tag, width):
    rows = []
    for line in lines:
        if line.startswith(tag + " "):
            parts = line[len(tag) + 1:].split()
            require(len(parts) == width and all(x.isdecimal() for x in parts), tag + " fields")
            rows.append(tuple(map(int, parts)))
    return rows


def payload_hash(data):
    h = 2166136261
    for byte in data:
        h = ((h ^ byte) * 16777619) & 0xffffffff
    return h


def controller(directory):
    lines = (directory / "block.trace").read_text().splitlines()
    require(len(lines) == 3, "one read, its two completion events and no write")
    request = re.search(r"virtio_blk_handle_read vdev (\S+) req (\S+) sector 1 nsectors 1$", lines[0])
    require(request, "controller read of sector 1")
    device, tag = request.groups()
    require(lines[1].endswith(f"virtio_blk_rw_complete vdev {device} req {tag} ret 0") and
            lines[2].endswith(f"virtio_blk_req_complete vdev {device} req {tag} status 0"),
            "normal completion for the same controller request")


def drive(case, disk):
    if case == "normal":
        return ["-drive", f"if=none,id=media,format=raw,readonly=on,file={disk}"]
    return ["-blockdev", f"driver=null-co,node-name=media,size=1024,read-only=on,"
            f"read-zeroes=on,latency-ns={SLOW_NS}"]


def devices(case, out):
    directory = out / case
    return ["-global", "virtio-mmio.force-legacy=false", *drive(case, out / "disk.raw"),
            "-device", "virtio-blk-device,drive=media,cyls=1,heads=1,secs=2",
            "-trace", f"events={out / 'trace.events'},file={directory / 'block.trace'}"]


def observe(out, case):
    directory = out / case
    lines = (directory / "uart.bin").read_text("ascii").splitlines()
    require([x for x in lines if x.startswith("NATIVE EL0 EXIT")] ==
            ["NATIVE EL0 EXIT PID 0 71", "NATIVE EL0 EXIT PID 1 72"], "both process exits")
    require([x for x in lines if x.startswith("NATIVE FIXED DROPPED")] ==
            ["NATIVE FIXED DROPPED 0"], "complete kernel scheduler trace")
    rows = parse_rows(lines, "NATIVE FIXED EVENT", 21)
    sleeps = [row for row in rows if row[1] == 2 and row[3] == 0]
    dispatches = [row for row in rows if row[1] != 0 and row[3] != 0 and row[4] == 0 and row[8] != 0]
    require([row[3] for row in rows if row[1] == 3] in ([0, 1], [1, 0]), "kernel process retirement")
    controller(directory)
    require((out / "trace.events").read_text().splitlines() == list(EVENTS), "controller trace settings")
    launch = read_json(directory / "launch.json")
    # Replay after moving a capture: only the original path names change.
    disk_flag, disk_spec = drive(case, out / "disk.raw")
    actual_spec = launch[launch.index(disk_flag) + 1]
    require((actual_spec == disk_spec if case == "slow" else
             actual_spec.startswith("if=none,id=media,format=raw,readonly=on,file=")
             and Path(actual_spec.split("file=", 1)[1]).name == "disk.raw"), "read-only backend")
    require(launch[launch.index("-smp") + 1] == "1" and launch[launch.index("-accel") + 1] == "tcg",
            "single emulated CPU")
    media = NORMAL[512:] if case == "normal" else bytes(512)
    (read,) = parse_rows(lines, "RTWAIT READ", 11)
    submitted, first_after, last_before, done, pending, length, checksum, sent, taken, used, status = read
    require((length, checksum, sent, taken, used, status) ==
            (512, payload_hash(media), 1, 1, 513, 0) and submitted <= done, "completed sector and queue")
    if pending:
        require(submitted <= first_after <= done and submitted <= last_before <= done, "pending samples")
    else:
        require(first_after == last_before == 0, "empty pending interval")
    (calendar,) = parse_rows(lines, "RTWAIT CALENDAR", 5)
    first, period, deadline, budget, count = calendar
    require((period, deadline, budget, count) == (25_000_000, 15_000_000, 5_000_000, 5),
            "declared release calendar and execution budget")
    jobs = parse_rows(lines, "RTWAIT JOB", 5)
    require(len(jobs) == count, "complete job count")
    state = 0x529
    observed = []
    for i, (job, release, start, finish, value) in enumerate(jobs):
        for sample in range(256):
            state = (((((state << 5) & 0xffffffff) | (state >> 27)) ^ sample) + 0x9e3779b9) & 0xffffffff
        require((job, release, value) == (i, first + i * period, state) and release <= start <= finish,
                f"job {i} absolute release, clock order or result")
        require(finish <= release + deadline, f"job {i} deadline missed by {finish-release-deadline} ns")
        require(finish - start <= budget, f"job {i} execution budget exceeded by {finish-start-budget} ns")
        overlap = pending >= 2 and first_after <= release <= finish <= last_before
        if case == "slow":
            require(overlap, f"job {i} outside proven outstanding read interval")
        observed.append(dict(job=i, release_ns=release, start_ns=start, finish_ns=finish,
                             response_ns=finish-release, execution_ns=finish-start,
                             slack_ns=release+deadline-finish, outstanding=overlap, result=value))
    require(len(sleeps) == 5 and len(dispatches) == 5 and
            any(row[4] == 1 and row[8] != 0 for row in rows), "five slot sleeps and frame redispatches")
    return dict(jobs=observed, submitted_ns=submitted, first_pending_after_ns=first_after,
                last_pending_before_ns=last_before, completed_ns=done, pending_observations=pending,
                read_bytes=length, read_fnv1a32=checksum, kernel_scheduler_rows=len(rows),
                periodic_slot_sleeps=len(sleeps), periodic_slot_dispatches=len(dispatches))


def verify(out):
    manifest = read_json(out / "package/manifest.json")
    hashes = [sha256(out / f"{app}.elf") for app in ("periodic", "reader")]
    require(manifest["policy"] == "fifo" and manifest["board"] == "virt" and
            manifest["block_read"] == dict(owner=1, sector_bytes=512, max_outstanding=1, svc=212) and
            manifest["console_write_slots"] == [0, 1], "FIFO and owner grant")
    slots = [(s["slot"], s["priority"], s["elf_sha256"]) for s in manifest["slots"]]
    require(slots == [(0, 7, hashes[0]), (1, 6, hashes[1])] and hashes[0] != hashes[1],
            "two distinct packaged ELFs and priorities")
    kernel_hash = sha256(out / "package/kernel.elf")
    require(kernel_hash == manifest["kernel_elf_sha256"], "packaged kernel digest")
    require((out / "disk.raw").read_bytes() == NORMAL, "unchanged ordinary disk")
    return dict(source=manifest["commit"], kernel_sha256=kernel_hash, periodic_sha256=hashes[0],
                reader_sha256=hashes[1], cases={case: observe(out, case) for case in CASES})


def build(out):
    env = dict(os.environ, CARGO_BUILD_JOBS="1", CARGO_NET_OFFLINE="true", CARGO_TARGET_DIR=str(out / "cargo"))
    for app in ("periodic", "reader"):
        features = ["--features", "reader"] if app == "reader" else []
        subprocess.run(["sh", "sdk/native-aarch64/build-rust.sh", *features, HERE / "guest/Cargo.toml",
                        out / f"{app}.elf"], cwd=ROOT, env=env, check=True)
    subprocess.run([sys.executable, "tools/build_native_el0.py", "--board", "virt", "--policy", "fifo",
                    "--elf", out / "periodic.elf", "--priority", "7", "--peer-elf", out / "reader.elf",
                    "--peer-priority", "6", "--block-read-owner", "1", "--console-write", "0",
                    "--console-write", "1", "--out", out / "package"], cwd=ROOT, env=env, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path, help="new output directory")
    mode.add_argument("--replay", type=Path, help="verify a previously captured output directory")
    args = parser.parse_args()
    if args.replay:
        out = args.replay.resolve()
        require(verify(out) == read_json(out / "result.json"), "replay differs from saved verdict")
    else:
        qemu = shutil.which("qemu-system-aarch64")
        if not qemu:
            parser.error("qemu-system-aarch64 is required")
        out = args.out.resolve()
        out.mkdir()
        build(out)
        (out / "disk.raw").write_bytes(NORMAL)
        (out / "trace.events").write_text("\n".join(EVENTS) + "\n")
        for case in CASES:
            boot(qemu, out / "package/kernel.elf", out / case, {0: 71, 1: 72}, False, devices(case, out))
        write_json(out / "result.json", verify(out))
    print("Verified five periodic jobs per boot, including five within the outstanding slow read.")


if __name__ == "__main__":
    main()
