"""Run one #509 cold boot on Linux/WSL. Output directory must be new."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import signal
import socket
import subprocess
import tempfile
import threading
import time

from gdb_remote import Remote, require

VERSION, UNKNOWN, COMPLETE = 0xc3004a00, 0xc3004aff, 0xc3004a01
MASK = (1 << 64) - 1
GOOD, BAD_ID, BAD_ARG = (0, 1, 0, 0), (-1, 0, 0, 0), (-2, 0, 0, 0)
CASES = [("version", VERSION, 0, GOOD), ("unknown", UNKNOWN, 0, BAD_ID),
         ("reserved", VERSION, 1, BAD_ARG), ("version", VERSION, 0, GOOD)]
MON = "monitor_enter_normal monitor_smc_entry monitor_enter_secure monitor_return_normal monitor_fault monitor_bad_handoff"
TEE = "tee_entry tee_return_smc tee_exception_park tee_panic_park"
KER = "_start jnox_tee_smc jnox_tee_resume"
READY = "JNOX M1 READY"
SMC, ERET = "030000d4", "e0039fd6"


def symbols(path, wanted):
    table = subprocess.check_output(["aarch64-linux-gnu-nm", "-g", "-n", path], text=True)
    found = {}
    for line in table.splitlines():
        row = line.split()
        if len(row) == 3 and row[2] in wanted.split():
            require(row[2] not in found, f"ambiguous {row[2]}")
            found[row[2]] = int(row[0], 16)
    require(found.keys() == set(wanted.split()), f"missing {set(wanted.split()) - found.keys()}")
    return found


def trace(r, s, mode, out, serial, result):
    """All breakpoints remain armed between events, including while waiting for READY."""
    inverse = {value: key for key, value in s.items()}
    require(len(inverse) == len(s), "aliased checkpoints")
    for addr in inverse:
        r.breakpoint(addr, True)
    current = r.get("PC")
    raw = out / "events.jsonl"

    def event(name, regs, **other):
        data = {"event": name, "registers": {k: hex(v) for k, v in regs.items()}, **other}
        with raw.open("a", encoding="utf-8") as f:
            f.write(json.dumps(data) + "\n")

    def stop_next():
        nonlocal current
        if current in inverse:
            addr = current
            r.breakpoint(addr, False)
            current = r.run("s")
            r.breakpoint(addr, True)
            if current in inverse:
                return
        current = r.run("c")

    def at(name, level, extra=(), opcode=None):
        stop_next()
        actual = inverse.get(current, hex(current))
        keys = ["PC", "CPSR", *extra]
        regs = {key: r.get(key) for key in keys}
        insn = r.request(f"m{current:x},4")
        event(actual, regs, instruction=insn, expected=name)
        require(actual == name, f"expected {name}, reached {actual}")
        require((regs["CPSR"] >> 2) & 3 == level, f"{name} CurrentEL")
        if opcode:
            require(insn == opcode, f"{name} instruction {insn}")
        return regs

    def el3(name, ns, target, opcode=None, exception=False):
        keys = ["SCR_EL3", "ELR_EL3", "SPSR_EL3"]
        if exception:
            keys.append("ESR_EL3")
        regs = at(name, 3, keys, opcode)
        require(regs["SCR_EL3"] & 1 == ns and regs["ELR_EL3"] == target
                and regs["SPSR_EL3"] & 15 == 5, f"{name}: NS/ELR/EL1h")
        if exception:
            require(regs["ESR_EL3"] >> 26 == 0x17 and regs["ESR_EL3"] & 65535 == 0,
                    f"{name}: SMC64 #0 syndrome")

    def read_regs(names):
        return {key: r.get(key) for key in names}

    require(current == 0, "reset PC")
    reset = read_regs(["PC", "CPSR", "SCR_EL3"])
    event("reset", reset)
    require(reset["CPSR"] & 15 == 13, "reset is EL3h")
    el3("monitor_enter_normal", 1, s["_start"], ERET)
    handoff = at("_start", 1, ["SCTLR_EL1", "CPACR_EL1"])
    require(handoff["SCTLR_EL1"] & 5 == 0, "initial MMU and D-cache off")
    vec = [f"V{i}" for i in range(32)]
    preserved = [f"X{i}" for i in range(4, 31)] + ["SP", *vec, "FPCR", "FPSR"]
    result["fp_remote_regnums"] = {key: r.register(key)[0] for key in ("V0", "FPSR", "FPCR")}
    cases = CASES if mode == "diagnostic" else CASES[:1]
    result["calls"] = []
    result["secure_entry_observations"] = []
    entries = 0
    for index, (label, fid, arg, reply) in enumerate(cases, 1):
        smc = at("jnox_tee_smc", 1, ["CPACR_EL1", *(f"X{i}" for i in range(8))], SMC)
        args = [fid, arg, 0, 0, 0, 0, 0, 0]
        require([smc[f"X{i}"] for i in range(8)] == args, "caller x0..x7")
        saved = read_regs(preserved)
        seeds = {}
        if mode == "diagnostic":
            # Alter only non-input registers while paused at the actual SMC. Restore the
            # original values before executing the first resumed instruction.
            seeds = {f"X{i}": 0x5090000000000000 | index << 8 | i for i in range(8, 31)}
            for i, key in enumerate(vec):
                seeds[key] = ((0x5090_aa00 + index * 32 + i) << 64) | (0xfedc_1234 + i)
            seeds.update(FPCR=1 << 22, FPSR=1 << 27)
            for key, value in seeds.items():
                r.set(key, value)
        before = read_regs(preserved) if seeds else saved
        event("caller-before", before, call=index, seeded=list(seeds))
        require(all(before[key] == value for key, value in seeds.items()), "seed readback")
        resume = smc["PC"] + 4
        el3("monitor_smc_entry", 1, resume, exception=True)
        target_entries = entries
        if fid == VERSION:
            el3("monitor_enter_secure", 0, s["tee_entry"], ERET)
            secure = at("tee_entry", 1, [f"X{i}" for i in range(8)])
            require([secure[f"X{i}"] for i in range(8)] == args, "TEE input tuple")
            if seeds:
                scratch = read_regs(seeds)
                event("secure-entry-scratch", scratch, call=index)
                nonzero = {key: hex(val) for key, val in scratch.items() if val}
                result["secure_entry_observations"].append({
                    "call": index, "registers": len(scratch), "nonzero": nonzero})
                require(not nonzero, f"caller values visible at secure entry: {nonzero}")
            entries += 1
            ret = at("tee_return_smc", 1, [f"X{i}" for i in range(5)], SMC)
            require([ret[f"X{i}"] for i in range(5)] ==
                    [COMPLETE, *[v & MASK for v in reply]], "private TEE completion tuple")
            el3("monitor_smc_entry", 0, ret["PC"] + 4, exception=True)
        el3("monitor_return_normal", 1, resume, ERET)
        ret = at("jnox_tee_resume", 1, [f"X{i}" for i in range(4)])
        after = read_regs(preserved)
        event("caller-after", after, call=index)
        require(ret["PC"] == resume, "original caller PC+4")
        actual = [ret[f"X{i}"] for i in range(4)]
        if actual[0] & (1 << 63):
            actual[0] -= 1 << 64
        require(tuple(actual) == reply, "public response")
        require((ret["CPSR"] ^ smc["CPSR"]) & 0xf00003df == 0, "NZCV/DAIF/mode")
        require(before == after, f"changed context: {[k for k in before if before[k] != after[k]]}")
        for key in seeds:
            r.set(key, saved[key])
        require(all(r.get(key) == saved[key] for key in seeds), "fixture restoration")
        result["calls"].append({"index": index, "case": label, "smc_pc": hex(smc["PC"]),
                                "return_pc": hex(resume), "reply": actual,
                                "tee_entries": entries - target_entries, "seeded": len(seeds)})

    # Keep watching for extra calls or faults until the independent UART channel says
    # READY. Its watcher interrupts the local GDB peer through the RSP interrupt byte.
    cancelled = threading.Event()

    def interrupt_ready():
        while not cancelled.wait(.015):
            if READY.encode() + b"\n" in serial.read_bytes().replace(b"\r", b""):
                r.sock.sendall(b"\x03")
                return

    watcher = threading.Thread(target=interrupt_ready, daemon=True)
    watcher.start()
    try:
        stop_next()
    finally:
        cancelled.set()
        watcher.join(1)
    ready = read_regs(["PC", "CPSR"])
    event("ready-stop", ready)
    require(current not in inverse, f"extra checkpoint {inverse.get(current)} before READY")
    require(ready["CPSR"] & 15 == 5 and ready["PC"] >= s["_start"], "kernel at READY")
    require(READY.encode() in serial.read_bytes(), "UART READY before debugger interrupt")
    require([c["tee_entries"] for c in result["calls"]] ==
            ([1, 0, 1, 1] if mode == "diagnostic" else [1]), "per-call entry counts")


def run(a, result):
    secure = a.mode != "default"
    files = {"kernel": a.kernel}
    if secure:
        require(a.monitor and a.tee and a.bios, "secure mode needs --monitor --tee --bios")
        files.update(monitor=a.monitor, tee=a.tee, bios=a.bios)
    result.update(inputs={k: {"name": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
                          for k, p in files.items()}, python=platform.python_version())
    result["observer_sha256"] = {name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                                 for name in ("observe.py", "gdb_remote.py")}
    result["qemu_version"] = subprocess.check_output(["qemu-system-aarch64", "--version"],
                                                    text=True).splitlines()[0]
    syms = {}
    if secure:
        syms = {**symbols(a.monitor, MON), **symbols(a.tee, TEE), **symbols(a.kernel, KER)}
        require((syms["_start"], syms["tee_entry"], syms["tee_return_smc"]) ==
                (0x40200000, 0x20000, 0x20040), "fixed image placement")
        require(syms["jnox_tee_resume"] == syms["jnox_tee_smc"] + 4, "ELF caller continuation")
        result["symbols"] = {k: hex(v) for k, v in syms.items()}
    expected = ["JNOX M1 BOOT"]
    if secure:
        cases = CASES if a.mode == "diagnostic" else CASES[:1]
        expected += [f"JNOX TEE {label} (" + ",".join(map(str, reply)) + ")"
                     for label, _, _, reply in cases]
        expected.append("JNOX TEE GATE SUPPORTED")
    expected.append(READY)
    serial = a.out / "serial.log"
    with tempfile.TemporaryDirectory(prefix="tee509-") as tmp:
        rsp = Path(tmp, "rsp")
        machine = "virt-6.2,secure=on,virtualization=off,gic-version=2" if secure else "virt-6.2,secure=off,virtualization=off,gic-version=2"
        cmd = ["qemu-system-aarch64", "-M", machine, "-cpu", "cortex-a72", "-smp", "1",
               "-m", "128M", "-accel", "tcg", "-nodefaults", "-nic", "none", "-display", "none",
               "-monitor", "none", "-serial", "file:" + str(serial)]
        if secure:
            cmd += ["-S", "-gdb", f"unix:{rsp},server=on,wait=off", "-bios", str(a.bios),
                    "-device", "loader,file=" + str(a.kernel)]
        else:
            cmd += ["-kernel", str(a.kernel)]
        result["argv"] = [arg.replace(str(rsp), "<private-socket>") for arg in cmd]
        with (a.out / "qemu.stderr").open("wb") as err:
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=err)
            try:
                if secure:
                    while not rsp.exists():
                        require(proc.poll() is None, "QEMU terminated during startup")
                        time.sleep(.02)
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                        sock.settimeout(a.timeout)
                        sock.connect(str(rsp))
                        trace(Remote(sock), syms, a.mode, a.out, serial, result)
                else:
                    while not serial.exists() or READY.encode() not in serial.read_bytes():
                        require(proc.poll() is None, "QEMU terminated before READY")
                        time.sleep(.02)
            finally:
                proc.terminate()
                try:
                    proc.wait(3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(3)
    data = serial.read_bytes()
    require(all(c in (10, 13) or 32 <= c < 127 for c in data), "UART contains non-printable bytes")
    lines = data.decode("ascii").splitlines()
    require(lines == expected, f"UART mismatch: {lines!r}")
    result["uart"] = lines


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode", choices=["ordinary", "diagnostic", "default"], required=True)
    for key in ("kernel", "monitor", "tee", "bios", "out"):
        p.add_argument("--" + key, type=Path, required=key in ("kernel", "out"))
    p.add_argument("--timeout", type=int, default=120)
    a = p.parse_args()
    require(1 <= a.timeout <= 180, "timeout must be 1..180s")
    a.out.mkdir(parents=True)
    result = {"mode": a.mode, "wall_timeout_seconds": a.timeout, "verdict": "FAIL"}

    def timed_out(*_):
        raise TimeoutError("observer wall timeout")

    signal.signal(signal.SIGALRM, timed_out)
    signal.alarm(a.timeout)
    try:
        run(a, result)
        result["verdict"] = "PASS"
    except Exception as exc:
        result["error"] = str(exc)
    finally:
        signal.alarm(0)
        (a.out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(a.mode, result["verdict"], result.get("error", ""))
    return int(result["verdict"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
