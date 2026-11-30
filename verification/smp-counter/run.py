"""Build, run one cold profile, or independently replay its UART capture on Linux."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

SRC = Path(__file__).resolve().parent
FILES = ("start.S", "probe.c", "probe.ld", "run.py")
EXPECTED_FREQ = 62_500_000
SAMPLES = 64
PROFILES = ("count0-single", "default-multi")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, obj):
    path.write_text(json.dumps(obj, indent=2) + "\n")


def tool(name):
    path = shutil.which(name)
    if path is None:
        raise ValueError(f"{name} is required")
    return str(Path(path).resolve())


def build(out):
    out.mkdir(parents=True, exist_ok=False)
    cc = tool("aarch64-linux-gnu-gcc")
    elf = out / "probe.elf"
    args = [cc, "-mcpu=cortex-a72", "-mgeneral-regs-only", "-O2", "-ffreestanding",
            "-fno-builtin", "-fno-stack-protector", "-fno-pic", "-no-pie", "-nostdlib", "-static",
            "-Wall", "-Wextra", "-Werror", "-Wl,--build-id=none", f"-Wl,-T,{SRC / 'probe.ld'}",
            str(SRC / "start.S"), str(SRC / "probe.c"), "-o", str(elf)]
    receipt = dict(argv=args, sources={f: sha(SRC / f) for f in FILES},
                   compiler=subprocess.check_output([cc, "--version"], text=True).splitlines()[0])
    save(out / "build.json", receipt)
    with (out / "build.log").open("wb") as log:
        subprocess.run(args, check=True, stdout=log, stderr=subprocess.STDOUT)
    symbols = subprocess.check_output([tool("aarch64-linux-gnu-nm"), "-n", elf], text=True)
    addresses = {parts[2]: int(parts[0], 16) for line in symbols.splitlines()
                 if len(parts := line.split()) == 3}
    stacks = [[addresses[f"__stack{cpu}_bottom"], addresses[f"__stack{cpu}_top"]] for cpu in (0, 1)]
    if not (addresses["_start"] == 0x40200000 and addresses["__bss_end"] <= stacks[0][0]
            and stacks[0][1] <= stacks[1][0] and all(b < t and t % 16 == 0 for b, t in stacks)):
        raise ValueError("ELF stack or entry layout")
    (out / "symbols.txt").write_text(symbols)
    receipt.update(elf_sha256=sha(elf), stacks=stacks, secondary_entry=addresses["secondary_entry"])
    save(out / "build.json", receipt)


def check(out):
    run = json.loads((out / "run.json").read_bytes())
    uart = out / "uart.bin"
    if run["profile"] not in PROFILES or run["argv"] != launch_argv(run["qemu"], run["elf"], run["profile"]):
        raise ValueError("recorded arguments disagree with the declared clock profile")
    if (run.get("timed_out") or run.get("returncode") != 0 or sha(uart) != run.get("uart_sha256")
            or sha(out / "qemu.stderr") != run.get("stderr_sha256")):
        raise ValueError("missing, changed, timed-out or unsuccessful QEMU capture")
    rows = [s.split() for s in uart.read_text("ascii").splitlines()]
    if len(rows) != SAMPLES + 5 or rows[1] != ["PSCI_HVC_CPU_ON", "0"] or rows[-1] != ["DONE", str(SAMPLES)]:
        raise ValueError("incomplete handshake or failed PSCI CPU_ON")
    if rows[3] != ["CONTEXT", str(0x504349)]:
        raise ValueError("secondary did not preserve the CPU_ON context ID")
    cpus = []
    stacks = run["stacks"]
    if not (len(stacks) == 2 and stacks[0][1] <= stacks[1][0]
            and all(t - b == 4096 and b % 4096 == 0 for b,t in stacks)):
        raise ValueError("expected disjoint 4 KiB stacks")
    for cpu, row in enumerate((rows[0], rows[2])):
        if len(row) != 8 or row[:2] != ["CPU", str(cpu)]:
            raise ValueError("invalid CPU row")
        mpidr, hz, el, sp, active_sp, sctlr = map(int, row[2:])
        bottom, top = stacks[cpu]
        if (mpidr & 0xff00ffffff != cpu or hz != EXPECTED_FREQ or el != 1
                or sp != top or not bottom <= active_sp <= top or active_sp % 16 or sctlr & 5):
            raise ValueError("unexpected CPU affinity, frequency, EL, stack or MMU/cache configuration")
        cpus.append(dict(mpidr=mpidr, hz=hz, el=el, entry_sp=sp, active_sp=active_sp, sctlr=sctlr))
    gaps = {key: [] for key in ("A0_B1", "B1_C0", "C0_D1", "D1_next_A0", "A0_C0", "B1_D1")}
    previous = None
    for gen, row in enumerate(rows[4:-1], 1):
        if len(row) != 6 or row[:2] != ["S", str(gen)]:
            raise ValueError("missing, duplicated or malformed sample")
        a, b, c, d = map(int, row[2:])
        if any(v < 0 or v >= 1 << 64 for v in (a, b, c, d)):
            raise ValueError("counter value outside u64")
        for name, gap in (("A0_B1", b-a), ("B1_C0", c-b), ("C0_D1", d-c),
                          ("A0_C0", c-a), ("B1_D1", d-b)):
            gaps[name].append(gap)
        if previous is not None:
            gaps["D1_next_A0"].append(a-previous)
        previous = d
    def summarize(values):
        return dict(samples=len(values), min_ticks=min(values), max_ticks=max(values),
                    strict=sum(v > 0 for v in values), ties=values.count(0),
                    reversals=sum(v < 0 for v in values))
    result = dict(profile=run["profile"], elf_sha256=run["elf_sha256"], uart_sha256=sha(uart),
                  cpus=cpus, psci_conduit="HVC", pairs={k: summarize(v) for k,v in gaps.items()})
    result["ordered"] = all(min(v) >= 0 for v in gaps.values())
    result["progress"] = all(max(gaps[key]) > 0 for key in ("A0_C0", "B1_D1"))
    return result


def launch_argv(qemu, elf, profile):
    counted = profile == "count0-single"
    args = [qemu, "-machine", "virt-6.2,gic-version=2,secure=off,virtualization=off",
            "-cpu", "cortex-a72,cntfrq=62500000", "-smp", "2", "-m", "128M",
            "-accel", "tcg,thread=" + ("single" if counted else "multi"),
            "-nodefaults", "-display", "none", "-monitor", "none", "-no-reboot",
            "-serial", "stdio", "-kernel", str(elf)]
    if counted:
        args += ["-icount", "shift=0,align=off,sleep=off"]
    return args


def boot(build_dir, profile, out):
    out.mkdir(parents=True, exist_ok=False)
    meta = json.loads((build_dir / "build.json").read_bytes())
    elf = build_dir / "probe.elf"
    if sha(elf) != meta["elf_sha256"] or meta["sources"] != {f: sha(SRC / f) for f in FILES}:
        raise ValueError("image or source differs from the build receipt")
    qemu = tool("qemu-system-aarch64")
    version = subprocess.check_output([qemu, "--version"], text=True).splitlines()[0]
    if "version 6.2." not in version:
        raise ValueError(f"expected QEMU 6.2, got {version}")
    args = launch_argv(qemu, elf, profile)
    record = dict(profile=profile, argv=args, qemu=qemu, elf=str(elf), elf_sha256=meta["elf_sha256"],
                  sources=meta["sources"], stacks=meta["stacks"], qemu_version=version,
                  qemu_sha256=sha(Path(qemu)), timeout_seconds=45)
    save(out / "run.json", record)
    uart = out / "uart.bin"
    with uart.open("wb") as stdout, (out / "qemu.stderr").open("wb") as stderr:
        try:
            process = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
                                     timeout=record["timeout_seconds"])
            record.update(returncode=process.returncode, timed_out=False)
        except subprocess.TimeoutExpired:
            record.update(returncode=None, timed_out=True)
    record.update(uart_sha256=sha(uart), stderr_sha256=sha(out / "qemu.stderr"))
    save(out / "run.json", record)
    result = check(out)
    save(out / "observations.json", result)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build").add_argument("build", type=Path)
    run = sub.add_parser("boot")
    run.add_argument("build", type=Path)
    run.add_argument("profile", choices=PROFILES)
    run.add_argument("out", type=Path)
    sub.add_parser("check").add_argument("out", type=Path)
    a = p.parse_args()
    if a.cmd == "build":
        build(a.build.resolve())
        return 0
    result = check(a.out) if a.cmd == "check" else boot(a.build.resolve(), a.profile, a.out.resolve())
    print(json.dumps(result))
    return int(not (result["ordered"] and result["progress"]))


if __name__ == "__main__":
    sys.exit(main())
