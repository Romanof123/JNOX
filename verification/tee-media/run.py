"""Boot four media cases and both storage regressions serially on Linux/WSL."""
import argparse
import json
from pathlib import Path
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import zipfile

from replay import CASES, check, check_run, expected, fixture, load, replay, sha

HERE = Path(__file__).resolve().parent
STORAGE = HERE.parent / "tee-storage"
if not STORAGE.is_dir():
    STORAGE = HERE / "tools/tee-storage"
sys.path.insert(0, str(STORAGE))
from observe_storage import Remote, linked_sites, symbols, timer_site

TRACE_EVENTS = ("virtio_blk_handle_read", "virtio_blk_handle_write", "virtio_blk_submit_multireq",
                "virtio_blk_rw_complete", "virtio_blk_req_complete")


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="ascii")


def qmp(stream, command):
    stream.write((json.dumps({"execute": command}) + "\n").encode())
    while True:
        reply = json.loads(stream.readline())
        if "event" not in reply:
            check("return" in reply, f"QMP {command}: {reply}")
            return reply


def checkpoints(profile):
    points = {}
    for role, names in [
        ("kernel", "jnox_tee_smc jnox_tee_resume jnox_tee_storage_smc jnox_tee_storage_resume"),
        ("monitor", "monitor_smc_entry monitor_enter_secure monitor_return_normal"),
        ("tee", "tee_entry tee_return_smc"),
    ]:
        points.update(symbols(profile / (role + ".elf"), names))
    counter, _, reg = timer_site(profile / "tee.elf")
    points["counter_readback"] = counter + 4
    return points, reg, linked_sites(profile, dict(points, trusted_counter=counter))


def dma_snapshot(remote, base):
    raw = remote.request(f"m{base:x},30")
    rows = list(struct.iter_unpack("<QIHH", bytes.fromhex(raw)))
    snapshot = {"base": base, "descriptors": raw, "contents": []}
    if any(any(row) for row in rows):
        for (addr, length, _, _), want in zip(rows, (16, 512, 1)):
            check(length == want and base <= addr <= base + 4096 - length, "descriptor within normal queue")
            snapshot["contents"].append(remote.request(f"m{addr:x},{length:x}"))
    return snapshot


def collect_cpu(remote, case, points, counter_reg, queue, log, qmp_stream, stats):
    pc = remote.get("PC")
    el = (remote.get("CPSR") >> 2) & 3
    check((pc, el) == (0, 3), "reset state")
    def write(row):
        log.write(json.dumps(row) + "\n")
        log.flush()
    write({"at": "reset", "pc": pc, "el": el})
    by_pc = {addr: name for name, addr in points.items()}
    check(len(by_pc) == len(points), "unique checkpoint addresses")
    for addr in by_pc:
        remote.breakpoint(addr, True)
    for i, (label, _, _) in enumerate(expected(case)):
        caller = "jnox_tee_storage_" if i else "jnox_tee_"
        sequence = [caller + "smc", "monitor_smc_entry", "monitor_enter_secure", "tee_entry"]
        if i:
            sequence.append("counter_readback")
        sequence += ["tee_return_smc", "monitor_smc_entry", "monitor_return_normal", caller + "resume"]
        for index, name in enumerate(sequence):
            if pc in by_pc:
                prev = pc
                remote.breakpoint(prev, False)
                pc = remote.run("s")
                remote.breakpoint(prev, True)
            if pc not in by_pc:
                pc = remote.run("c")
            row = {"at": by_pc.get(pc), "pc": pc, "el": (remote.get("CPSR") >> 2) & 3,
                   "opcode": remote.request(f"m{pc:x},4")}
            check(row["at"] == name, f"{label}: expected {name}, got {row}")
            if index in (0, 3) or name == "tee_return_smc" or name.endswith("resume"):
                count = 8 if index in (0, 3) else 5 if name == "tee_return_smc" else 4
                row["regs"] = [remote.get(f"X{n}") for n in range(count)]
            if name.startswith("monitor_"):
                for key in ("scr", "spsr", "elr"):
                    row[key] = remote.get(key.upper() + "_EL3")
                if name == "monitor_smc_entry":
                    row["esr"] = remote.get("ESR_EL3")
            if name == "counter_readback":
                row.update(reg=counter_reg, ticks=remote.get(counter_reg))
            if index == 0 and label in ("begin", "complete", "fail", "final"):
                stats[label] = qmp(qmp_stream, "query-blockstats")
                row["dma"] = dma_snapshot(remote, queue)
            write(row)
    for addr in by_pc:
        remote.breakpoint(addr, False)
    check(remote.request("D") == "OK", "resume after final observation")


def run_case(images, out, qemu, identity, case):
    d = out / case
    d.mkdir()
    profile = images / "media"
    manifest = load(images / "manifest.json")
    hashes = {name: sha(profile / name) for name in ("kernel.elf", "monitor.elf", "tee.elf", "combined.bin")}
    check(hashes == manifest["profiles"]["media"]["sha256"], "images match build manifest")
    points, reg, sites = checkpoints(profile)
    queue = symbols(profile / "kernel.elf", "jnox_tee_media_queue")["jnox_tee_media_queue"]
    disk = d / "disk.raw"
    if case != "absent":
        disk.write_bytes(fixture(case))
    before = sha(disk) if disk.exists() else None
    (d / "trace.events").write_text("\n".join(TRACE_EVENTS) + "\n")
    if case == "eio":
        (d / "blkdebug.conf").write_text('[inject-error]\nevent = "read_aio"\nsector = "1"\nerrno = "5"\nonce = "on"\n')
    with tempfile.TemporaryDirectory() as temp:
        rsp_sock = Path(temp) / "gdb"
        qmp_sock = Path(temp) / "qmp"
        cmd = [str(qemu), "-M", "virt-6.2,secure=on,virtualization=off,gic-version=2",
               "-cpu", "cortex-a72,cntfrq=62500000", "-smp", "1", "-m", "128M",
               "-accel", "tcg,thread=single", "-icount", "shift=0,align=off,sleep=off", "-nodefaults",
               "-nic", "none", "-display", "none", "-monitor", "none", "-no-reboot", "-serial", "file:uart.bin",
               "-bios", str(profile / "combined.bin"), "-device", "loader,file=" + str(profile / "kernel.elf"),
               "-global", "virtio-mmio.force-legacy=false", "-trace", "events=trace.events,file=block.trace",
               "-S", "-gdb", f"unix:{rsp_sock},server=on,wait=off", "-qmp", f"unix:{qmp_sock},server=on,wait=off"]
        if case != "absent":
            backend = ("blkdebug:blkdebug.conf:" if case == "eio" else "") + "disk.raw"
            cmd += ["-drive", "if=none,id=media,format=raw,readonly=on,rerror=report,file=" + backend,
                    "-device", "virtio-blk-device,drive=media"]
        receipt = dict(identity, case=case, argv=cmd, cwd=str(d), sha256=hashes, sites=sites, disk_before=before)
        save(d / "boot.json", receipt)
        with (d / "qemu.stderr").open("wb") as err:
            proc = subprocess.Popen(cmd, cwd=d, stdin=subprocess.DEVNULL, stdout=err, stderr=err)
            try:
                while not (rsp_sock.exists() and qmp_sock.exists()):
                    check(proc.poll() is None, "QEMU startup; inspect " + str(d / "qemu.stderr"))
                    time.sleep(.01)
                with socket.socket(socket.AF_UNIX) as rsp, socket.socket(socket.AF_UNIX) as ctl:
                    rsp.connect(str(rsp_sock))
                    ctl.connect(str(qmp_sock))
                    with ctl.makefile("rwb", buffering=0) as stream, (d / "cpu.jsonl").open("w") as events:
                        check("QMP" in json.loads(stream.readline()), "QMP greeting")
                        qmp(stream, "qmp_capabilities")
                        save(d / "qmp-block.json", qmp(stream, "query-block"))
                        stats = {}
                        collect_cpu(Remote(rsp), case, points, reg, queue, events, stream, stats)
                        serial = d / "uart.bin"
                        while not serial.exists() or b"JNOX M1 READY\n" not in serial.read_bytes().replace(b"\r", b""):
                            check(proc.poll() is None, "QEMU exited before READY")
                            time.sleep(.01)
                        stats["ready"] = qmp(stream, "query-blockstats")
                        save(d / "qmp-stats.json", stats)
                        qmp(stream, "quit")
                        check(proc.wait(timeout=5) == 0, "QEMU graceful shutdown")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
    receipt["disk_after"] = sha(disk) if disk.exists() else None
    receipt["artifacts"] = {p.name: sha(p) for p in sorted(d.iterdir()) if p.name != "boot.json"}
    save(d / "boot.json", receipt)
    check_run(out, manifest, case)
    print("PASS", case, flush=True)


def run(images, out):
    out.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(images / "manifest.json", out / "manifest.json")
    shutil.copytree(images / "host", out / "host")
    shutil.copyfile(HERE / "replay.py", out / "replay.py")
    qemu = Path(shutil.which("qemu-system-aarch64")).resolve()
    identity = {"qemu_version": subprocess.check_output([qemu, "--version"], text=True).splitlines()[0],
                "qemu_sha256": sha(qemu), "runner_sha256": sha(HERE / "run.py")}
    for case in CASES:
        signal.alarm(90)
        try:
            run_case(images, out, qemu, identity, case)
        finally:
            signal.alarm(0)
    # The regression replay checks the same build manifest against these source pins.
    shutil.copyfile(HERE / "sources.json", out / "failure-sources.json")
    for kind in ("version", "storage"):
        for mode in ("uart", "trace"):
            cmd = [sys.executable, "-B", str(STORAGE / "observe_storage.py"), "--images", str(images),
                   "--profile", kind, "--out", str(out / (kind + "-" + mode))]
            if mode == "trace":
                cmd.append("--trace")
            subprocess.run(cmd, check=True, timeout=120)
    regression = load(out / "storage-trace/result.json")
    for name in (*regression["observer_sha256"], "replay.py"):
        origin = (STORAGE / name).resolve()
        dest = out / "tools" / origin.parent.name / origin.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(origin, dest)
    for file in (HERE / "run.py", HERE / "contract.md", HERE / "sources.json", HERE / "controls.py"):
        shutil.copyfile(file, out / file.name)
    replay(out)
    subprocess.run([sys.executable, "-B", str(out / "controls.py"), str(out), "--out", str(out / "controls.json")],
                   check=True)


def archive(out, path):
    files = sorted(p for p in out.rglob("*") if p.is_file())
    with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.relative_to(out))
        z.writestr("SHA256SUMS", "".join(f"{sha(p)}  {p.relative_to(out).as_posix()}\n" for p in files))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    def watchdog(*_):
        raise TimeoutError("90-second host watchdog")
    signal.signal(signal.SIGALRM, watchdog)
    run(args.images.resolve(), args.out.resolve())
    if args.archive:
        archive(args.out, args.archive)
