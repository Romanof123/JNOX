#!/usr/bin/env python3
"""Build and check a normal JNOX ELF directly and under its EL2 host."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from qemu_capture import request

TARGET = "aarch64-unknown-none-softfloat"
IPA_BASE, PA_BASE, RAM_SIZE = 0x40000000, 0x48000000, 0x04000000
PAGE = 4096
DESC_ADDRESS = 0x0000FFFFFFFFF000


def need(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(*args):
    return subprocess.check_output(["git", "-C", ROOT, *args], text=True).strip()


def symbols(path):
    result = {}
    listing = subprocess.check_output(["llvm-nm", "--defined-only", path], text=True)
    for line in listing.splitlines():
        fields = line.split()
        if len(fields) == 3 and re.fullmatch(r"[0-9a-fA-F]+", fields[0]):
            result[fields[2]] = int(fields[0], 16)
    return result


class Memory:
    """Read real CPU physical pages through QMP after stopping the VM."""
    def __init__(self, qmp, scratch):
        self.qmp, self.scratch = qmp, scratch
        self.pages = {}

    def page(self, address):
        base = address & -PAGE
        if base not in self.pages:
            request(self.qmp, "pmemsave", val=base, size=PAGE, filename=str(self.scratch))
            page = self.scratch.read_bytes()
            need(len(page) == PAGE, "short physical page")
            self.pages[base] = page
        return self.pages[base]

    def bytes(self, address, size):
        offset = address % PAGE
        take = min(PAGE - offset, size)
        result = self.page(address)[offset:offset + take]
        return result if take == size else result + self.bytes(address + take, size - take)


def stage2_leaves(memory, root):
    """Decode the active profile's linked three-level stage-2 translation tables."""
    leaves = {}
    seen = set()

    def walk(table, base, shift):
        need(table % PAGE == 0 and table not in seen and len(seen) < 16, "invalid stage-2 table")
        seen.add(table)
        for index, (desc,) in enumerate(struct.iter_unpack("<Q", memory.page(table))):
            kind = desc & 3
            if kind == 0:
                continue
            ipa = base | index << shift
            dest = desc & DESC_ADDRESS
            if shift > 12 and kind == 3:
                walk(dest, ipa, shift - 9)
            else:
                need(kind == (3 if shift == 12 else 1), "reserved stage-2 descriptor")
                size = 1 << shift
                need(dest % size == 0, "misaligned stage-2 mapping")
                leaves[ipa] = (dest, size)
    walk(root, 0, 30)
    return leaves


def guest_result(memory, app, guest, to_pa):
    kernel_syms = symbols(guest)
    spaces = [v for k, v in kernel_syms.items() if "native_el0_mmu" in k and "SPACES" in k]
    need(len(spaces) == 1, "guest address space root is missing or ambiguous")
    app_syms = symbols(app)

    def read(name, size):
        va = app_syms[name]
        table = spaces[0]
        for shift in (30, 21, 12):
            slot = table + ((va >> shift) & 511) * 8
            desc = int.from_bytes(memory.bytes(to_pa(slot), 8), "little")
            need(desc & 3 == 3, f"unmapped guest app symbol {name}")
            table = desc & DESC_ADDRESS
        return int.from_bytes(memory.bytes(to_pa(table + va % PAGE), size), "little")
    actual = {name: read(name, size) for name, size in
              (("sensor_argc", 4), ("sensor_count", 4), ("sensor_yields", 4), ("sensor_sum", 8))}
    need(actual == dict(sensor_argc=5, sensor_count=16, sensor_yields=4, sensor_sum=3960),
         f"unexpected guest app memory {actual}")
    return actual


def baseline(memory, app, guest, pc):
    # This guest identity-maps its own kernel text. Either PC in the two-word
    # WFE/back-edge loop can be sampled when QMP stops the direct boot.
    loop = struct.pack("<II", 0xd503205f, 0x17ffffff)
    starts = [va for va in (pc, pc - 4) if memory.bytes(va, 8) == loop]
    need(len(starts) == 1, "direct guest did not park in its terminal WFE loop")
    return {"app": guest_result(memory, app, guest, lambda ipa: ipa), "park_start": starts[0]}


def hosted(memory, app, guest, host):
    host_syms = symbols(host)
    leaves = stage2_leaves(memory, host_syms["HV_STAGE2_ROOT"])
    expected = {IPA_BASE + off: (PA_BASE + off, 1 << 21) for off in range(0, RAM_SIZE, 1 << 21)}
    expected.update({0x08000000: (host_syms["HV_GICD_SHADOW"], PAGE),
                     0x08010000: (host_syms["HV_GICC_SHADOW"], PAGE)})
    need(leaves == expected, "stage-2 RAM and private GIC shadow map differ from contract")

    def to_pa(ipa):
        need(IPA_BASE <= ipa < IPA_BASE + RAM_SIZE, "guest stage-1 pointer outside RAM")
        base = ipa & -(1 << 21)
        return leaves[base][0] + (ipa - base)

    return {"app": guest_result(memory, app, guest, to_pa), "stage2_root": host_syms["HV_STAGE2_ROOT"],
            "ram_blocks_2m": len(leaves) - 2, "guest_private_gic_pages": 2,
            "other_stage2_leaves": 0}


def run_vm(out, machine_args, last, expected_el, inspect=None, timeout=30):
    out.mkdir()
    qemu = shutil.which("qemu-system-aarch64")
    uart, errors = out / "uart.bin", out / "qemu.stderr"
    with tempfile.TemporaryDirectory(prefix="jnox-hv-") as temp:
        sock = Path(temp) / "qmp"
        cmd = [qemu, *machine_args, "-cpu", "cortex-a72", "-smp", "1", "-accel", "tcg",
               "-nodefaults", "-display", "none", "-monitor", "none", "-serial", "file:" + str(uart),
               "-qmp", f"unix:{sock},server=on,wait=off"]
        with errors.open("wb") as err:
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=err)
        try:
            start = time.monotonic()
            while True:
                data = uart.read_bytes() if uart.exists() else b""
                need(len(data) < 65536, "unexpected UART volume")
                if last in data.replace(b"\r\n", b"\n").splitlines():
                    break
                need(proc.poll() is None and time.monotonic() - start < timeout,
                     f"{out.name}: missing {last!r}; UART tail {data[-700:]!r}; stderr {errors.read_bytes()[-300:]!r}")
                time.sleep(0.02)
            with socket.socket(socket.AF_UNIX) as client:
                client.settimeout(4)
                client.connect(str(sock))
                with client.makefile("rwb", buffering=0) as stream:
                    need("QMP" in json.loads(stream.readline()), "missing QMP greeting")
                    request(stream, "qmp_capabilities")
                    request(stream, "stop")
                    need(not request(stream, "query-status")["running"], "QMP CPU did not stop")
                    registers = request(stream, "human-monitor-command", **{"command-line": "info registers"})
                    observed = re.search(r"\bEL([0-3])[ht]\b", registers)
                    need(observed and int(observed.group(1)) == expected_el,
                         f"terminal CPU exception level: {registers[-260:]}")
                    pc = int(re.search(r"\bPC=([0-9a-fA-F]+)\b", registers).group(1), 16)
                    observations = inspect(Memory(stream, Path(temp) / "page.bin"), pc) if inspect else {}
                    request(stream, "quit")
            lines = uart.read_bytes().decode("ascii").splitlines()
            return {"uart_sha256": sha(uart), "lines": lines, "terminal_el": expected_el,
                    "terminal_pc": pc, **observations}
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path, help="fresh private output directory")
    args = p.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True)
    revision = git("rev-parse", "HEAD")
    env = dict(os.environ, CARGO_BUILD_JOBS="1", CARGO_TARGET_DIR=str(out / "host-target"))
    subprocess.run([sys.executable, str(Path(__file__).with_name("package_guest.py")), out / "guest"],
                   cwd=ROOT, check=True)
    subprocess.run(["cargo", "build", "--locked", "--manifest-path", ROOT / "hypervisor/Cargo.toml",
                    "--release", "--target", TARGET, "-j1"], cwd=ROOT, env=env, check=True)
    host = out / "host-target" / TARGET / "release/jnox-hypervisor"
    guest, app = out / "guest/kernel.elf", out / "guest/app.elf"
    identities = [sha(x) for x in (host, guest, app)]
    app_id = "NATIVE EL0 ELF " + sha(app)
    direct = run_vm(out / "direct", ["-machine", "virt,virtualization=off,gic-version=2", "-m", "128M",
                    "-kernel", guest], b"NATIVE EL0 EXIT 43", 1, lambda mem, pc: baseline(mem, app, guest, pc))
    need(direct["lines"].count(app_id) == 1 and direct["lines"][-1] == "NATIVE EL0 EXIT 43", "direct app oracle")
    machine = ["-machine", "virt,virtualization=on,gic-version=2", "-m", "256M", "-kernel", host]
    name = "name=opt/org.jnox/guest-elf,file="
    vm = run_vm(out / "hosted", [*machine, "-fw_cfg", name + str(guest)], b"HOST RUNS COMPLETE", 2,
                lambda mem, _pc: hosted(mem, app, guest, host))
    guest_outputs = [line[6:] for line in vm["lines"] if line.startswith("GUEST ")]
    need(guest_outputs == direct["lines"] * 2, "hosted guest UART differs from two direct boots")
    for epoch in (1, 2):
        begin = vm["lines"].index(f"HOST GUEST ENTER {epoch}")
        end = vm["lines"].index(f"HOST GUEST PARKED {epoch}")
        epoch_outputs = [s[6:] for s in vm["lines"][begin + 1:end] if s.startswith("GUEST ")]
        need(epoch_outputs == direct["lines"], f"guest output did not belong to epoch {epoch}")
    def values(label):
        prefix = "HOST " + label + " "
        return [int(line[len(prefix):], 16) for line in vm["lines"] if line.startswith(prefix)]
    hcr, = values("HCR")
    vtcr, = values("VTCR")
    vttbr, = values("VTTBR")
    need(hcr & 1 == 1 and (vttbr & DESC_ADDRESS) == vm["stage2_root"], "inactive or incorrect stage-2 root")
    need(vtcr & 63 == 25 and (vtcr >> 6) & 3 == 1 and (vtcr >> 14) & 3 == 0,
         "expected a 39-bit, 4 KiB, level-1 stage-2 walk")
    need(values("TIMER INTID") == [26, 26], "expected physical EL2 timer interrupts at both guest parks")
    need([p & 31 for p in values("TIMER SPSR")] == [5, 5], "guest parks must originate in EL1h")
    timer_pcs = values("TIMER ELR")
    need(len(timer_pcs) == 2 and all(pc in (direct["park_start"], direct["park_start"] + 4) for pc in timer_pcs),
         "hosted guest timers must interrupt the same park loop seen in the direct boot")
    markers = [line for line in vm["lines"] if line.startswith("HOST ")]
    for marker in ("HOST EL2 READY", "HOST STAGE2 ON", "HOST GUEST ENTER 1", "HOST GUEST PARKED 1",
                   "HOST GUEST ENTER 2", "HOST GUEST PARKED 2", "HOST RUNS COMPLETE"):
        pos = next((i for i, line in enumerate(markers) if line == marker or line.startswith(marker + " ")), None)
        need(pos is not None, f"missing ordered host milestone: {marker}")
        markers = markers[pos + 1:]
    controls = {}
    invalid = out / "not-a-guest.bin"
    invalid.write_bytes(b"invalid guest image")
    wrong_arch = out / "wrong-machine.elf"
    wrong_image = bytearray(guest.read_bytes())
    struct.pack_into("<H", wrong_image, 18, 62)  # ELF e_machine = EM_X86_64
    wrong_arch.write_bytes(wrong_image)
    for label, extra in (("missing", []), ("truncated", ["-fw_cfg", name + str(invalid)]),
                         ("wrong_machine", ["-fw_cfg", name + str(wrong_arch)])):
        trial = run_vm(out / label, [*machine, *extra], b"HOST REJECT GUEST IMAGE", 2)
        need(not any(line.startswith(("HOST GUEST ENTER", "GUEST ")) for line in trial["lines"]),
             "rejected image entered a guest")
        controls[label] = trial
    need(identities == [sha(x) for x in (host, guest, app)], "trial input changed")
    result = {"source": revision, "tree": git("rev-parse", "HEAD^{tree}"), "host_sha256": identities[0],
              "guest_kernel_sha256": identities[1], "app_sha256": identities[2],
              "qemu": subprocess.check_output(["qemu-system-aarch64", "--version"], text=True).splitlines()[0],
              "direct": direct, "hosted": vm, "controls": controls}
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print("PASS: direct guest, two hosted runs, stage-2 isolation map and three refusal controls")


if __name__ == "__main__":
    main()
