"""Build the Arm EL2 bench and check CPU contention using unmodified Linux."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
IMAGE_SHA = "4eb5c87867473f20f5ce5084c23f3dff587c84327f3fbba0cfe3157133c20c29"
TARGET = "aarch64-unknown-none-softfloat"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def initramfs(executable):
    data = bytearray()
    for index, (name, mode, content, major, minor) in enumerate([
        ("dev", 0o040755, b"", 0, 0),
        ("dev/console", 0o020600, b"", 5, 1),
        ("init", 0o100755, executable, 0, 0),
        ("TRAILER!!!", 0, b"", 0, 0),
    ], 1):
        fields = [index, mode, 0, 0, 1, 0, len(content), 0, 0, major, minor, len(name)+1, 0]
        data.extend(("070701" + "".join(f"{v:08x}" for v in fields) + name).encode() + b"\0")
        data.extend(bytes(-len(data) % 4))
        data.extend(content)
        data.extend(bytes(-len(data) % 4))
    return data


def build(work, image):
    check(sha(image) == IMAGE_SHA, "unexpected Linux Image")
    shutil.copyfile(image, work / "Image")
    subprocess.run(["cargo", "build", "--offline", "--locked", "--release", "-j1",
                    "--manifest-path", ROOT / "hypervisor/Cargo.toml", "--target", TARGET,
                    "--target-dir", work / "build", "--features", "control-bench"], check=True)
    shutil.copyfile(work / "build" / TARGET / "release/jnox-hypervisor", work / "host")
    for name in ("idle", "spin", "control", "late"):
        app = name in ("control", "late")
        src = "control.S" if app else "init.S"
        flags = ["-D" + name.upper()] if name in ("idle", "late") else []
        subprocess.run(["clang", "--target=aarch64-none-elf", "-nostdlib", "-fuse-ld=lld",
                        "-Wl,-Ttext=0x40000000" if app else "-Wl,-Ttext=0x410000",
                        "-Wl,--build-id=none", *flags, HERE / src, "-o", work / name], check=True)
        if app:
            subprocess.run(["llvm-objcopy", "-O", "binary", "-j", ".text", work / name,
                            work / (name + ".bin")], check=True)
        else:
            cpio = initramfs((work / name).read_bytes())
            (work / (name + ".cpio")).write_bytes(cpio)
            dts = (HERE.parent / "linux-host-entry/guest.dts.in").read_text()
            dts = dts.replace("@INITRD_END@", hex(0x48000000 + len(cpio))).replace("@CHALLENGE@", "12345678")
            subprocess.run(["dtc", "-I", "dts", "-O", "dtb", "-o", work / (name + ".dtb")],
                           input=dts.encode(), check=True)
    nm = subprocess.check_output(["llvm-nm", work / "spin"], text=True)
    return int(re.search(r"^([a-f0-9]+) T busy$", nm, re.M)[1], 16)


def validate(raw, mode, busy):
    text = raw.decode("ascii", "replace")
    lines = text.splitlines()
    check("HOST STAGE2 ON" in lines and "GUEST LOAD-ON!" in lines and
          lines[-1:] == ["CONTROL STOP EL2"], "missing Linux or control lifecycle")
    for marker in ("smp: Brought up 1 node, 1 CPU", "Run /init as init process"):
        check(any(line.startswith("GUEST [") and line.endswith(marker) for line in lines), marker)
    clocks = [line for line in lines if line.startswith("CONTROL HZ ")]
    check(len(clocks) == 1, "ambiguous physical counter frequency")
    hz = int(clocks[0].split()[-1], 16)
    check(hz >= 1000 and hz % 1000 == 0, "invalid tick conversion")
    ms = hz // 1000
    rows = [[int(x, 16) for x in line.split()[2:]]
            for line in lines if line.startswith("CONTROL JOB ")]
    check(len(rows) == (5 if mode == "late" else 50), "wrong job count")
    active = []
    starts = []
    finishes = []
    for i, row in enumerate(rows):
        job, target, irq, pc, pstate, progress, start, output, end, missed = row
        check(job == i + 1 and target == rows[0][1] + i * ms * 20, "wrong release phase")
        check(target <= irq <= start <= end and output == (job << 8 | 16), "invalid timing or result")
        check(missed in (0, 1), "malformed verdict")
        if mode == "late" and job == 5:
            check(end - start >= 14 * ms, "missing deliberate delay")
        check((end > target + 10 * ms) == bool(missed) == (mode == "late" and job == 5),
              f"deadline disagreement at job {job}")
        if pstate & 31 == 0 and pc in (busy, busy + 4):
            check(not active or progress > active[-1], "guest counter stopped")
            active.append(progress)
        starts.append((start - target) * 1000000 / hz)
        finishes.append((end - target) * 1000000 / hz)
    if mode == "idle":
        check(not active, "spin detected in idle control")
    else:
        check(len(active) >= len(rows) * 0.9 and active[0] > 0, "insufficient direct spin observations")
    return dict(mode=mode, frequency=hz, jobs=len(rows), misses=sum(row[-1] for row in rows),
                spin_samples=len(active), max_start_delay_us=max(starts),
                max_response_us=max(finishes), min_margin_us=round(10000-max(finishes), 3))


def run(work, out, name, busy):
    mode = name.split("-")[0]
    guest = "idle" if mode == "idle" else "spin"
    app = "late" if mode == "late" else "control"
    args = ["qemu-system-aarch64", "-machine", "virt,virtualization=on,gic-version=2",
            "-m", "512M", "-cpu", "cortex-a72", "-smp", "1", "-accel", "tcg",
            "-nodefaults", "-display", "none", "-monitor", "none", "-no-reboot",
            "-kernel", "host", "-serial", "file:serial"]
    for key, filename in (("linux-image", "Image"), ("linux-initrd", guest+".cpio"),
                          ("linux-dtb", guest+".dtb"), ("control", app+".bin")):
        args += ["-fw_cfg", f"name=opt/org.jnox/{key},file={filename}"]
    serial = work / "serial"
    serial.write_bytes(b"")
    with subprocess.Popen(args, cwd=work, stderr=subprocess.PIPE) as proc:
        try:
            limit = time.monotonic() + 90
            while proc.poll() is None and time.monotonic() < limit:
                trace = serial.read_bytes()
                if any(x in trace for x in (b"CONTROL STOP EL2", b"HOST UNHANDLED", b"HOST PANIC",
                       b"CONTROL TRAP", b"HOST REJECT", b"Kernel panic", b"HOST LINUX POWERED OFF")):
                    break
                time.sleep(0.05)
        finally:
            proc.terminate()
            _, errors = proc.communicate(timeout=5)
    raw = serial.read_bytes()
    (out / (name+".uart")).write_bytes(raw)
    if b"CONTROL STOP EL2" not in raw:
        print(errors.decode(errors="replace")[-500:], raw[-650:])
    result = validate(raw, mode, busy)
    print(name, result, flush=True)
    return result


def replay(directory):
    receipt = json.loads((directory / "results.json").read_text())
    check(receipt["inputs"]["Image"] == IMAGE_SHA, "wrong Linux reference")
    busy = int(receipt["spin_pc"], 16)
    reports = []
    for name in ("idle", "spin-1", "spin-2", "spin-3", "late"):
        raw = (directory / (name + ".uart")).read_bytes()
        report = validate(raw, name.split("-")[0], busy)
        reports.append(report)
        print(name, report)
    check(reports == receipt["runs"], "published metrics differ from UART")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--replay", type=Path)
    parser.add_argument("image", type=Path, nargs="?")
    parser.add_argument("output", type=Path, nargs="?")
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    if args.replay:
        replay(args.replay)
        return
    if not args.image or not args.output:
        parser.error("supply a Linux Image and a new output directory")
    args.output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as path:
        work = Path(path)
        busy = build(work, args.image)
        results = dict(spin_pc=hex(busy), inputs={p.name: sha(p) for p in work.iterdir() if p.is_file()},
                       qemu=subprocess.check_output(["qemu-system-aarch64", "--version"], text=True).splitlines()[0],
                       runs=[])
        for name in (["spin-1"] if args.smoke else ["idle", "spin-1", "spin-2", "spin-3", "late"]):
            results["runs"].append(run(work, args.output, name, busy))
            (args.output / "results.json").write_text(json.dumps(results, indent=2)+"\n")


if __name__ == "__main__":
    main()
