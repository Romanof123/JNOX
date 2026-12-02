"""Observe a submitted disk read that stays outstanding until the frozen guest reaches READY."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import time

from replay import CALL, READ, OLD, GOOD, BEGIN, COMPLETE, POLL, FAIL, TICKS, check, fixture

CASES = ("good", "silent", "good-slow-cpu", "silent-slow-cpu")
TRACE_EVENTS = ("virtio_blk_handle_read", "virtio_blk_handle_write", "virtio_blk_rw_complete", "virtio_blk_req_complete")


def machine_clock(case):
    return "shift=%d,align=off,sleep=off" % (5 if case.endswith("slow-cpu") else 0)

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def observe(directory, case, frozen):
    command = json.loads((directory / "command.json").read_bytes())
    check(command[command.index("-icount")+1] == machine_clock(case), "instruction-count setting")
    check((directory/"trace.events").read_text().splitlines() == list(TRACE_EVENTS), "enabled controller events")
    lines = (directory / "uart.bin").read_bytes().decode("ascii").splitlines()
    check(lines[:4] == ["JNOX M1 BOOT", "JNOX TEE version (0,1,0,0)", "JNOX TEE GATE SUPPORTED",
                        "JNOX TEE MEDIA CLOCK hz=62500000 deadline=1250000"], "guest boot and clock")
    check(len(lines) == 11 and lines[-1] == "JNOX M1 READY", "guest reached READY")
    rows = []
    for line in (lines[4], lines[5], lines[7], lines[8]):
        row = CALL.fullmatch(line)
        check(row, "call record")
        rows.append((row[1], *(int(n, 0) for n in row.groups()[1:])))
    prior, begin, terminal, final = rows
    read = READ.fullmatch(lines[6])
    check(read and int(read[1]) == 1, "sector 1")
    start, end, errno, count = map(int, read.groups()[1:5])
    times = [*prior[4:6], *begin[4:6], start, end, *terminal[4:6], *final[4:6]]
    check(times == sorted(times) and start < end, "ordered guest counter samples")
    check(prior[:4] == ("prior", POLL, 0, 0) and prior[6:] == (0, OLD, 0, 0), "cold value")
    check(begin[:4] == ("begin", BEGIN, 0, 0) and begin[6:] == (0, 1, 0, 0), "active ticket")
    good = case.startswith("good")
    check(final[:4] == ("final", POLL, 0, 0) and final[6:] == (0, GOOD if good else OLD, 0, 0),
          "final protected value")
    check(terminal[:4] == (("complete", COMPLETE, 1, GOOD) if good else ("fail", FAIL, 1, 0))
          and terminal[7:] == (0, 0, 0), "callback and reserved outputs")
    if good:
        check((errno, count, read[6], terminal[6]) == (0, 512, "0x43464732", 0)
              and lines[-2] == "JNOX TEE MEDIA PASS outcome=committed", "normal control")
    else:
        check((errno, count, read[6]) == (-110, 0, "none"), "local driver timeout")
        if case == "silent":
            banner = "FAIL case=driver" if frozen else "PASS outcome=transport-timeout"
            check(terminal[6] == -5 and terminal[5] - begin[4] < TICKS and lines[-2] == "JNOX TEE MEDIA " + banner,
                  "failure reported within secure deadline")
        else:
            banner = "FAIL case=deadline" if frozen else "PASS outcome=secure-timeout"
            check(terminal[6] == -110 and terminal[4] - begin[5] >= TICKS
                  and lines[-2] == "JNOX TEE MEDIA " + banner, "secure expiry")
    events = (directory / "block.trace").read_text().splitlines()
    check(events, "no observed block submission")
    request = re.search(r"virtio_blk_handle_read vdev (\S+) req (\S+) sector 1 nsectors 1$", events[0])
    check(request and len(events) == (3 if good else 1), "one read and observed completion count")
    if good:
        device, req = request.groups()
        check(events[1].endswith(f"virtio_blk_rw_complete vdev {device} req {req} ret 0")
              and events[2].endswith(f"virtio_blk_req_complete vdev {device} req {req} status 0"), "completion of same read")
    state = json.loads((directory / "qmp.json").read_bytes())
    check(state["query-status"]["running"] and len(state["query-block"]) == len(state["query-blockstats"]) == 1,
          "one attached device in running VM")
    dev = state["query-block"][0]["inserted"]
    check(dev["ro"] and dev["drv"] == ("raw" if good else "null-co"), "expected read-only backing device")
    io = state["query-blockstats"][0]["stats"]
    check((io["rd_operations"], io["rd_bytes"], io["wr_operations"], io["wr_bytes"]) ==
          ((1, 512, 0, 0) if good else (0, 0, 0, 0)), "completed I/O counts at READY")
    if good:
        check((directory/"disk.raw").read_bytes() == fixture("good"), "unchanged control disk")
    return dict(driver_errno=errno, secure_status=terminal[6], final_word=hex(final[7]),
                read_ticks=end-start, terminal_lower_ticks=terminal[4]-begin[5],
                terminal_upper_ticks=terminal[5]-begin[4], guest_banner=lines[-2])


def boot(images, qemu, root, case, frozen):
    from run import qmp
    d = root / case
    d.mkdir()
    profile = images / "media"
    before = None
    if case.startswith("good"):
        (d / "disk.raw").write_bytes(fixture("good"))
        before = digest(d / "disk.raw")
        drive = ["-drive", "if=none,id=media,format=raw,readonly=on,file=disk.raw"]
    else:
        # QEMU null-co measures latency on the host real-time clock. The guest keeps running.
        drive = ["-blockdev", "driver=null-co,node-name=media,size=1024,read-only=on,latency-ns=3600000000000"]
    (d / "trace.events").write_text("\n".join(TRACE_EVENTS)+"\n")
    with tempfile.TemporaryDirectory() as temp:
        sock = Path(temp) / "qmp"
        cmd = [str(qemu), "-M", "virt-6.2,secure=on,virtualization=off,gic-version=2", "-cpu",
               "cortex-a72,cntfrq=62500000", "-smp", "1", "-m", "128M", "-accel", "tcg,thread=single",
               "-icount", machine_clock(case),
               "-nodefaults", "-nic", "none", "-display", "none",
               "-monitor", "none", "-no-reboot", "-serial", "file:uart.bin", "-bios", str(profile/"combined.bin"),
               "-device", "loader,file="+str(profile/"kernel.elf"), "-global", "virtio-mmio.force-legacy=false",
               "-trace", "events=trace.events,file=block.trace", "-qmp", f"unix:{sock},server=on,wait=off",
               # Explicit geometry avoids a host-side boot-sector probe during device realization.
               *drive, "-device", "virtio-blk-device,drive=media,cyls=1,heads=1,secs=2"]
        (d / "command.json").write_text(json.dumps(cmd, indent=2)+"\n")
        with (d / "qemu.stderr").open("wb") as log:
            proc = subprocess.Popen(cmd, cwd=d, stdout=log, stderr=log, stdin=subprocess.DEVNULL)
            try:
                limit = time.monotonic() + 30
                serial = d / "uart.bin"
                while not (serial.exists() and b"JNOX M1 READY" in serial.read_bytes()):
                    check(proc.poll() is None, "QEMU exit: "+(d/"qemu.stderr").read_text())
                    check(time.monotonic() < limit, "host watchdog")
                    time.sleep(.01)
                with socket.socket(socket.AF_UNIX) as client:
                    client.settimeout(3)
                    client.connect(str(sock))
                    with client.makefile("rwb", buffering=0) as stream:
                        check("QMP" in json.loads(stream.readline()), "QMP handshake")
                        qmp(stream, "qmp_capabilities")
                        state = {k: qmp(stream, k)["return"] for k in ("query-status", "query-block", "query-blockstats")}
                        (d/"qmp.json").write_text(json.dumps(state, indent=2)+"\n")
            finally:
                # End this isolated test VM at READY. The slow backend stays outstanding.
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=5)
    if before:
        check(digest(d/"disk.raw") == before, "unchanged good disk")
    return observe(d, case, frozen)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--images", type=Path)
    mode.add_argument("--replay", type=Path, help="validate one extracted capture without QEMU")
    p.add_argument("--out", type=Path, help="fresh destination for new boots")
    p.add_argument("--frozen", action="store_true", help="expect the original #527 diagnostic banners")
    args = p.parse_args()
    if args.replay:
        if args.out or args.frozen:
            p.error("replay uses the recorded contract and writes no files")
        saved = json.loads((args.replay/"result.json").read_bytes())
        check(set(saved["cases"]) == set(CASES), "complete capture")
        for case in CASES:
            verdict = observe(args.replay/case, case, saved["frozen"])
            check(verdict == saved["cases"][case], "replayed verdict " + case)
            print(case, verdict)
        return
    if not args.out:
        p.error("--images requires --out")
    images, out = args.images.resolve(), args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    manifest = json.loads((images/"manifest.json").read_bytes())
    hashes = {name: digest(images/"media"/name) for name in manifest["profiles"]["media"]["sha256"]}
    check(hashes == manifest["profiles"]["media"]["sha256"], "media build hashes")
    qemu = Path(shutil.which("qemu-system-aarch64")).resolve()
    record = dict(images=hashes, qemu_sha256=digest(qemu), sources=manifest["sources"], frozen=args.frozen, cases={})
    for case in CASES:
        record["cases"][case] = boot(images, qemu, out, case, args.frozen)
        print(case, record["cases"][case], flush=True)
    (out/"result.json").write_text(json.dumps(record, indent=2)+"\n")


if __name__ == "__main__":
    main()
