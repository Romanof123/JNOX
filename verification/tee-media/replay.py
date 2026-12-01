"""Replay the read-only media evidence using Python's standard library."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import sys

VERSION, PRIVATE = 0xc3004a00, 0xc3004a01
BEGIN, COMPLETE, POLL, FAIL = range(0xc3004a10, 0xc3004a14)
OLD, GOOD, BAD = 0x43464731, 0x43464732, 0xa19b37e4
TICKS = 1_250_000
CASES = ("good", "bad", "eio", "absent")
MASK = (1 << 64) - 1
CALL = re.compile(r"JNOX TEE MEDIA CALL case=(\w+) fid=(0x[0-9a-f]+) arg1=(\d+) "
                  r"arg2=(0x[0-9a-f]+) before=(\d+) after=(\d+) status=(-?\d+) "
                  r"out1=(\d+) out2=(\d+) out3=(\d+)")
READ = re.compile(r"JNOX TEE MEDIA READ lba=(\d+) before=(\d+) after=(\d+) "
                  r"status=(-?\d+) bytes=(\d+) word=(none|0x[0-9a-f]+)")


def check(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(path.read_bytes())


def fixture(case):
    sector0 = (BAD if case in ("good", "eio") else GOOD).to_bytes(4, "little")
    sector1 = (BAD if case == "bad" else GOOD).to_bytes(4, "little")
    return sector0 + bytes([0x75]) * 508 + sector1 + bytes([0xab]) * 508


def expected(case):
    success = case in ("good", "bad")
    word = BAD if case == "bad" else GOOD
    status = {"good": 0, "bad": -74, "absent": -5, "eio": -5}[case]
    active = GOOD if case == "good" else OLD
    return [
        ("version", [VERSION, 0, 0], [0, 1, 0, 0]),
        ("prior", [POLL, 0, 0], [0, OLD, 0, 0]),
        ("begin", [BEGIN, 0, 0], [0, 1, 0, 0]),
        ("complete" if success else "fail", [COMPLETE if success else FAIL, 1, word if success else 0], [status, 0, 0, 0]),
        ("final", [POLL, 0, 0], [0, active, 0, 0]),
    ]


def check_uart(data, case):
    lines = data.decode("ascii").splitlines()
    check(lines[:4] == ["JNOX M1 BOOT", "JNOX TEE version (0,1,0,0)", "JNOX TEE GATE SUPPORTED",
                        "JNOX TEE MEDIA CLOCK hz=62500000 deadline=1250000"], "UART boot and timer")
    outcome = {"good": "committed", "bad": "rejected", "eio": "fallback", "absent": "fallback"}[case]
    check(len(lines) == 11 and lines[-2:] == ["JNOX TEE MEDIA PASS outcome=" + outcome, "JNOX M1 READY"],
          "UART count, outcome and READY")
    calls = []
    for (label, arguments, reply), line in zip(expected(case)[1:], (lines[4], lines[5], lines[7], lines[8])):
        match = CALL.fullmatch(line)
        check(match and match[1] == label, "UART call " + label)
        values = [int(field, 0) for field in match.groups()[1:]]
        check(values[:3] == arguments and values[5:] == reply, "UART request/reply " + label)
        calls.append(values[3:5])
    read = READ.fullmatch(lines[6])
    check(read and int(read[1]) == 1, "UART sector")
    start, end, driver, length = map(int, read.groups()[1:5])
    if case in ("good", "bad"):
        check((driver, length, int(read[6], 0)) == (0, 512, expected(case)[3][1][2]), "little-endian word from LBA1")
    else:
        check((driver, length, read[6]) == (-5 if case == "eio" else -19, 0, "none"), "device errno and no returned data")
    stamps = calls[0] + calls[1] + [start, end] + calls[2] + calls[3]
    check(stamps == sorted(stamps) and start < end and calls[2][1] - calls[1][0] < TICKS, "read within live ticket")
    return calls


def check_controller(data, case):
    lines = data.splitlines()
    if case == "absent":
        check(not lines, "unexpected block traffic on device-free boot")
        return
    patterns = [
        r"virtio_blk_handle_read vdev (0x[0-9a-f]+) req (0x[0-9a-f]+) sector 1 nsectors 1",
        r"virtio_blk_rw_complete vdev (0x[0-9a-f]+) req (0x[0-9a-f]+) ret " + ("-5" if case == "eio" else "0"),
        r"virtio_blk_req_complete vdev (0x[0-9a-f]+) req (0x[0-9a-f]+) status " + ("1" if case == "eio" else "0"),
    ]
    check(len(lines) == len(patterns), "expected exactly one read and no additional controller operations")
    matches = [re.search(pattern + "$", line) for pattern, line in zip(patterns, lines)]
    check(all(matches), "LBA and sector count, backend result and virtio completion status")
    check(len({m[1] for m in matches}) == 1 and len({m[2] for m in matches}) == 1,
          "same controller/request throughout completion")


def check_counts(samples, case):
    done = "complete" if case in ("good", "bad") else "fail"
    check(set(samples) == {"begin", done, "final", "ready"}, "QMP sampling checkpoints")
    for label, sample in samples.items():
        rows = sample["return"]
        if case == "absent":
            check(not rows, "no QMP device statistics on absent boot")
            continue
        check(len(rows) == 1 and rows[0]["device"] == "media", "QMP backend identity")
        stats = rows[0]["stats"]
        ok = int(case != "eio" and label != "begin")
        err = int(case == "eio" and label != "begin")
        counts = [stats[k] for k in ("rd_operations", "rd_bytes", "failed_rd_operations", "wr_operations", "wr_bytes",
                                     "failed_wr_operations", "invalid_rd_operations", "invalid_wr_operations")]
        check(counts == [ok, 512 * ok, err, 0, 0, 0, 0, 0], "QMP actual disk operations at " + label)


def check_cpu(events, sites, case, windows):
    check(events[0] == {"at": "reset", "pc": 0, "el": 3}, "EL3 reset")
    at = 1
    for i, (label, args, reply) in enumerate(expected(case)):
        caller = "jnox_tee_storage_" if i else "jnox_tee_"
        names = [caller + "smc", "monitor_smc_entry", "monitor_enter_secure", "tee_entry"]
        if i:
            names.append("counter_readback")
        names += ["tee_return_smc", "monitor_smc_entry", "monitor_return_normal", caller + "resume"]
        seq = events[at:at + len(names)]
        at += len(names)
        check([row["at"] for row in seq] == names, "architectural route " + label)
        for name, row in zip(names, seq):
            check(row["el"] == (3 if name.startswith("monitor_") else 1), "exception level at " + name)
            site = sites[name]
            check((row["pc"], row["opcode"]) == (site["pc"], site["instruction"]), "linked instruction at " + name)
        src, exc, enter, tee = seq[:4]
        if label in ("begin", "complete", "fail", "final"):
            dma = src["dma"]
            base = dma["base"]
            check(0x40000000 <= base < 0x48000000 and base % 4096 == 0, "normal RAM queue address")
            descriptors = list(struct.iter_unpack("<QIHH", bytes.fromhex(dma["descriptors"])))
            if case == "absent":
                check(descriptors == [(0, 0, 0, 0)] * 3 and not dma["contents"], "absent device has no active descriptors")
            else:
                check([(n, f, nxt) for _, n, f, nxt in descriptors] == [(16, 1, 1), (512, 3, 2), (1, 2, 0)]
                      and all(base <= a <= base + 4096 - n for a, n, _, _ in descriptors),
                      "input header, writable 512-byte data and status stay in normal RAM")
                header, payload, device_status = map(bytes.fromhex, dma["contents"])
                check(len(payload) == 512, "DMA data length")
                if label == "begin":
                    check(header == bytes(16) and payload == bytes(512), "clean queue before transaction")
                else:
                    check(struct.unpack("<IIQ", header) == (0, 0, 1), "VIRTIO_BLK_T_IN request for LBA1")
                    check(device_status == (b"\x01" if case == "eio" else b"\0"), "device-written DMA status")
                    if case != "eio":
                        check(payload == fixture(case)[512:], "entire DMA buffer matches the actual LBA1 sector")
        secure, back, leave, resume = seq[-4:]
        check(src["opcode"] == secure["opcode"] == "030000d4" and enter["opcode"] == leave["opcode"] == "e0039fd6",
              "SMC64 and ERET")
        check(src["regs"] == tee["regs"] == args + [0] * 5, "actual request including reserved registers " + label)
        raw_reply = [v & MASK for v in reply]
        check(secure["regs"] == [PRIVATE] + raw_reply and resume["regs"] == raw_reply, "secure and returned reply " + label)
        check(resume["pc"] == src["pc"] + 4, "original normal caller continuation")
        for row, ns, dest in ((exc, 1, resume), (enter, 0, tee), (back, 0, secure), (leave, 1, resume)):
            check(row["scr"] & 1 == ns and row["spsr"] & 15 == 5 and row["elr"] == dest["pc"] + (4 if row is back else 0),
                  "EL3 world selection and continuation")
        check(all(row["esr"] >> 26 == 0x17 and row["esr"] & 0xffff == 0 for row in (exc, back)), "SMC64 exceptions")
        if i:
            tick = seq[4]
            opcode = int.from_bytes(bytes.fromhex(sites["trusted_counter"]["instruction"]), "little")
            check(opcode & ~31 == 0xd53be020 and tick["reg"] == "X" + str(opcode & 31)
                  and tick["pc"] == sites["trusted_counter"]["pc"] + 4
                  and windows[i-1][0] <= tick["ticks"] <= windows[i-1][1], "trusted physical counter within caller interval")
    check(at == len(events), "unexpected architectural checkpoint")


def check_run(root, manifest, case):
    d = root / case
    receipt = load(d / "boot.json")
    hashes = manifest["profiles"]["media"]["sha256"]
    check(receipt["sha256"] == hashes and receipt["case"] == case, "same ELF and firmware bytes across cold boots")
    argv = receipt["argv"]
    for key, value in (("-M", "virt-6.2,secure=on,virtualization=off,gic-version=2"),
                       ("-cpu", "cortex-a72,cntfrq=62500000"), ("-smp", "1"), ("-m", "128M"),
                       ("-accel", "tcg,thread=single"), ("-icount", "shift=0,align=off,sleep=off"),
                       ("-global", "virtio-mmio.force-legacy=false"), ("-serial", "file:uart.bin"),
                       ("-trace", "events=trace.events,file=block.trace")):
        check(argv.count(key) == 1 and argv[argv.index(key) + 1] == value, "boot launch " + key)
    check(argv.count("-bios") == 1 and argv[argv.index("-bios") + 1].endswith("/media/combined.bin")
          and sum(v.startswith("loader,file=") and v.endswith("/media/kernel.elf") for v in argv) == 1,
          "media kernel and ROM loaded")
    for name, digest in receipt["artifacts"].items():
        check(sha(d / name) == digest, "artifact " + name)
    status = load(d / "qmp-block.json")
    devices = status["return"]
    if case == "absent":
        check(not devices and receipt["disk_before"] is None and receipt["disk_after"] is None and "-drive" not in argv,
              "no block backend")
    else:
        backend = ("blkdebug:blkdebug.conf:" if case == "eio" else "") + "disk.raw"
        check(len(devices) == 1 and devices[0]["device"] == "media" and devices[0]["inserted"]["ro"] is True
              and devices[0]["inserted"]["image"]["filename"] == backend and argv.count("-drive") == 1
              and argv[argv.index("-drive") + 1] == "if=none,id=media,format=raw,readonly=on,rerror=report,file=" + backend,
              "actual read-only backend and injection selection")
        disk = d / "disk.raw"
        check(disk.read_bytes() == fixture(case) and receipt["disk_before"] == receipt["disk_after"] == sha(disk),
              "complete read-only disk with opposing LBA0 decoy")
    windows = check_uart((d / "uart.bin").read_bytes(), case)
    check_controller((d / "block.trace").read_text(), case)
    check_counts(load(d / "qmp-stats.json"), case)
    events = [json.loads(line) for line in (d / "cpu.jsonl").read_text().splitlines()]
    check_cpu(events, receipt["sites"], case, windows)
    return receipt


def replay(root):
    if (root / "SHA256SUMS").is_file():
        listing = {}
        for line in (root / "SHA256SUMS").read_text().splitlines():
            digest, name = line.split("  ", 1)
            check(name not in listing, "unique file digest")
            listing[name] = digest
        files = {p.relative_to(root).as_posix(): sha(p) for p in root.rglob("*") if p.is_file() and p != root / "SHA256SUMS"}
        check(listing == files, "whole packet file inventory and SHA-256")
    manifest = load(root / "manifest.json")
    profiles = manifest["profiles"]
    for role, source in manifest["sources"].items():
        check(source["build_input"] == "verified Git blobs" and len(source["canonical_build_bytes_sha256"]) == 64,
              "canonical source " + role)
    check(profiles["media"]["features"] == {"monitor": "storage-bench", "tee": "storage-bench", "kernel": "tee-media-bench"},
          "opt-in media profile")
    for name in ("monitor.elf", "tee.elf", "combined.bin"):
        check(profiles["media"]["sha256"][name] == profiles["storage"]["sha256"][name], "unchanged " + name)
    identities = set()
    for case in CASES:
        receipt = check_run(root, manifest, case)
        check(receipt["runner_sha256"] == sha(root / "run.py"), "actual media runner bytes")
        identities.add((receipt["qemu_sha256"], receipt["qemu_version"]))
        print("PASS", case, receipt["disk_after"] or "no device")
    check(len(identities) == 1, "one QEMU binary")
    subprocess.run([sys.executable, "-B", str(root / "tools/tee-storage/replay.py"), str(root)], check=True)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    replay(parser.parse_args().packet)
