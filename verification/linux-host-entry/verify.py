#!/usr/bin/env python3
"""Check Linux direct boot, then its real entry and console under the JNOX EL2 host."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import userspace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "verification/native-hypervisor"), str(ROOT / "tools")]
from observe import Observer, symbols
from qemu_capture import request

TARGET = "aarch64-unknown-none-softfloat"
IMAGE_SHA = "4eb5c87867473f20f5ce5084c23f3dff587c84327f3fbba0cfe3157133c20c29"
CPIO_SHA = "ffadc8e8e3229fa7fe5a34dc3d0a437f05675cd0a359b7adec21bcddcdbb34f8"
RELEASE = "6.18.65-0-virt"
ENTRY, FDT, INITRD, DELTA = 0x40200000, 0x47e00000, 0x48000000, 0x10000000


def require(condition, why):
    if not condition:
        raise ValueError(why)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_fdt(out, initrd, challenge):
    source = (HERE / "guest.dts.in").read_text().replace("@CHALLENGE@", challenge)
    source = source.replace("@INITRD_END@", hex(INITRD + initrd.stat().st_size))
    dts, dtb = out / "guest.dts", out / "guest.dtb"
    dts.write_text(source)
    subprocess.run(["dtc", "-I", "dts", "-O", "dtb", "-o", dtb, dts], check=True)
    return dtb


def startup_socket(sockpath, proc):
    for _ in range(200):
        if proc.poll() is not None:
            raise RuntimeError(f"QEMU exited before opening {sockpath.name}")
        if sockpath.exists():
            sock = socket.socket(socket.AF_UNIX)
            sock.settimeout(120)
            sock.connect(str(sockpath))
            return sock
        time.sleep(.025)
    raise TimeoutError(f"QEMU did not open {sockpath.name}")


def capture_entry(gdb, qmp, host, files, scratch, full):
    r = Observer(gdb)
    host_symbols = symbols(host)
    r.stop(host_symbols["hv_guest_eret"], 9)
    hcr, vttbr, vtcr = (r.reg(name) for name in ("HCR_EL2", "VTTBR_EL2", "VTCR_EL2"))
    root = vttbr & 0x0000fffffffff000
    require(hcr & 1 and root == host_symbols["HV_STAGE2_ROOT"], "active stage-2 root mismatch")
    require(r.reg("ELR_EL2") == ENTRY and r.reg("SPSR_EL2") & 15 == 5, "EL2 return state mismatch")
    r.stop(ENTRY, 5)
    regs = {name: r.reg(name) for name in ("PC", "CPSR", "X0", "X1", "X2", "X3")}
    # QEMU versions expose the non-secure bank under different GDB XML names.
    sctlr = next((key for key in ("SCTLR_EL1", "SCTLR", "SCTLR_NS") if key in r.regs), None)
    require(sctlr is not None, f"missing EL1 SCTLR in QEMU XML: {[k for k in r.regs if 'SCTLR' in k]}")
    regs["SCTLR_EL1"] = r.reg(sctlr)
    require([regs[name] for name in ("X0", "X1", "X2", "X3")] == [FDT, 0, 0, 0], "Linux boot registers")
    require(regs["CPSR"] & 0x3cf == 0x3c5 and regs["SCTLR_EL1"] & 1 == 0, "Linux EL1 entry state")
    require(not request(qmp, "query-status")["running"], "QEMU did not stop at the first Linux instruction")
    observed = {}
    for ipa, path in files:
        request(qmp, "pmemsave", val=ipa + DELTA, size=path.stat().st_size, filename=str(scratch))
        observed[path.name] = digest(scratch)
        require(observed[path.name] == digest(path), f"EL1-entry physical {path.name} contents differ")
    require(r.mem(ENTRY, 8) == int.from_bytes(files[0][1].read_bytes()[:8], "little"), "guest entry translation")
    require(r.mem(FDT, 4) == int.from_bytes(b"\xd0\x0d\xfe\xed", "little"), "guest DTB translation")
    result = {"registers": regs, "hcr_el2": hcr, "vtcr_el2": vtcr, "vttbr_el2": vttbr,
              "stage2_root": root, "live_input_sha256": observed}
    if full:
        result["stage2_map"] = userspace.read_map(ROOT, qmp, scratch, root)
    return result


def capture_console(qmp, proc, serial, challenge):
    start = last_change = time.monotonic()
    previous = 0
    while True:
        data = serial.read_bytes()
        now = time.monotonic()
        if len(data) != previous:
            last_change = now
            previous = len(data)
        require(len(data) < 2_000_000, "unexpected console volume")
        if proc.poll() is not None:
            raise ValueError(f"QEMU exited before observation: {proc.returncode}")
        if (b"HOST UNHANDLED" in data or b"HOST LINUX POWERED OFF" in data) and now - last_change > .3:
            break
        if now - last_change >= 12 or now - start >= 90:
            break
        time.sleep(.05)
    request(qmp, "stop")
    registers = request(qmp, "human-monitor-command", **{"command-line": "info registers"})
    lines = serial.read_bytes().decode("utf-8", errors="replace").splitlines()
    host = [line for line in lines if line.startswith("HOST ")]
    guest = [line[6:] for line in lines if line.startswith("GUEST ")]
    require("HOST LINUX EL1 ENTER" in host, "missing host Linux entry marker")
    release = next((s for s in guest if "Linux version " + RELEASE in s), None)
    require(release is not None, f"no Linux {RELEASE} serial banner; last host lines {host[-5:]!r}")
    host_registers = {}
    for line in host:
        match = re.fullmatch(r"HOST (ESR|FAR|IPA|ELR|SPSR) (0x[0-9a-fA-F]+)", line)
        if match:
            host_registers[match[1]] = int(match[2], 16)
    response = hashlib.sha256(challenge.encode("ascii")).hexdigest()
    return {"guest_release": RELEASE, "guest_lines": len(guest), "last_guest_line": guest[-1],
            "linux_earlycon": any("earlycon:" in s for s in guest),
            "fresh_kernel_command_line": any("Kernel command line:" in s and challenge in s for s in guest),
            "real_tty_console": any(re.search(r"console \[ttyAMA0\] enabled", s) for s in guest),
            "pid1": "JNOX_LINUX_INIT pid=1" in guest,
            "pid1_challenge": f"JNOX_LINUX_INIT command=sha256sum result={response}" in guest,
            "pid1_requested_off": "JNOX_LINUX_INIT action=poweroff" in guest,
            "host_diagnostic": next((s for s in reversed(host) if "UNHANDLED" in s or "POWERED OFF" in s), None),
            "trap": host_registers, "terminal_el": int(re.search(r"\bEL([0-3])[ht]\b", registers)[1]),
            "terminal_pc": int(re.search(r"\bPC=([0-9a-fA-F]+)\b", registers)[1], 16)}


def hosted(out, host, image, initrd, dtb, challenge, full=False):
    serial = out / "hosted-serial.log"
    with tempfile.TemporaryDirectory(prefix="jnox-linux-") as tmp:
        temp = Path(tmp)
        args = ["qemu-system-aarch64", "-machine", "virt,virtualization=on,gic-version=2", "-m", "512M",
                "-cpu", "cortex-a72", "-smp", "1", "-accel", "tcg", "-nodefaults", "-display", "none",
                "-monitor", "none", "-nic", "none", "-serial", "file:" + str(serial), "-S",
                "-gdb", f"unix:{temp/'gdb'},server=on,wait=off", "-qmp", f"unix:{temp/'qmp'},server=on,wait=off",
                "-kernel", str(host)]
        if full:
            args.extend(["-d", "int", "-D", str(out/"exceptions.log"),
                         "-trace", "enable=gic_acknowledge_irq", "-trace", "enable=gic_cpu_read",
                         "-trace", "enable=gic_cpu_write"])
        for item, file in (("image", image), ("initrd", initrd), ("dtb", dtb)):
            args.extend(["-fw_cfg", f"name=opt/org.jnox/linux-{item},file={file}"])
        (out / "hosted-argv.json").write_text(json.dumps(args, indent=2) + "\n")
        with (out / "hosted-qemu.stderr").open("wb") as error:
            proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=error)
        try:
            with startup_socket(temp/"qmp", proc) as q, q.makefile("rwb", buffering=0) as qmp:
                require("QMP" in json.loads(qmp.readline()), "missing QMP greeting")
                request(qmp, "qmp_capabilities")
                with startup_socket(temp/"gdb", proc) as gdb:
                    files = ((ENTRY, image), (FDT, dtb), (INITRD, initrd))
                    entry = capture_entry(gdb, qmp, host, files, temp/"mem", full)
                if not request(qmp, "query-status")["running"]:
                    request(qmp, "cont")
                console = capture_console(qmp, proc, serial, challenge)
                return {"entry": entry, "console": console, "serial_sha256": digest(serial)}
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fixture", type=Path, required=True, help="#502 verification/linux-guest directory")
    p.add_argument("--package", type=Path, required=True, help="prepared #502 offline package")
    p.add_argument("--out", type=Path, required=True, help="new private output directory")
    p.add_argument("--userspace", action="store_true", help="require two hosted PID 1 runs, timer and VM shutdown")
    args = p.parse_args()
    fixture, package, out = (v.resolve() for v in (args.fixture, args.package, args.out))
    require(__debug__, "run Python with assertions enabled")
    image, initrd = package / "Image", package / "initramfs.cpio"
    require((digest(image), digest(initrd)) == (IMAGE_SHA, CPIO_SHA), "Linux payload hash mismatch")
    out.mkdir(parents=True)
    subprocess.run([sys.executable, fixture / "baseline.py", "direct", "--package", package, "--out", out/"direct"], check=True)
    direct = json.loads((out / "direct/result.json").read_text())
    env = dict(os.environ, CARGO_BUILD_JOBS="1", CARGO_TARGET_DIR=str(out / "target"))
    subprocess.run(["cargo", "build", "--locked", "--manifest-path", ROOT / "hypervisor/Cargo.toml", "--release",
                    "--target", TARGET, "--features", "linux-guest", "-j1"], cwd=ROOT, env=env, check=True)
    host = out / "target" / TARGET / "release/jnox-hypervisor"
    result = {"source": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                   "tree": subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], cwd=ROOT, text=True).strip(),
                   "host_sha256": digest(host),
                   "direct": {k: direct[k] for k in ("package", "qemu_version", "observed", "serial_sha256")}}
    boots = []
    for epoch in range(2 if args.userspace else 1):
        trial = out
        if args.userspace:
            trial = out / f"hosted-{epoch + 1}"
            trial.mkdir()
        challenge = secrets.token_hex(16)
        require(all(boot["challenge"] != challenge for boot in boots), "reused hosted challenge")
        dtb = build_fdt(trial, initrd, challenge)
        boot = hosted(trial, host, image, initrd, dtb, challenge, args.userspace)
        boot.update({"challenge": challenge, "dtb_sha256": digest(dtb)})
        require((digest(image), digest(initrd)) == (IMAGE_SHA, CPIO_SHA), "Linux payload changed after boot")
        boots.append(boot)
        if args.userspace:
            result["hosted"] = boots
            boot["devices"] = userspace.observations(trial, package)
        else:
            result.update(boot)
        (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(boot["console"]))
        if args.userspace:
            userspace.check(boot, symbols(host), fixture, trial)
    print("PASS: two hosted Linux PID 1 boots and shutdown" if args.userspace else
          "PASS: verified Linux EL1 entry, identical payload bytes and a Linux-produced version banner")


if __name__ == "__main__":
    main()
