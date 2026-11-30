"""Observe the functional one-vCPU Linux virtual interrupt and shutdown profile."""
import importlib.util
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct


def load_tool(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_map(root, qmp, scratch, address):
    native = load_tool("jnox_native_map", root/"verification/native-hypervisor/verify.py")
    memory = native.Memory(qmp, scratch)
    leaves = native.stage2_leaves(memory, address)
    block = 2 << 20
    expected = {0x40000000 + n * block: (0x50000000 + n * block, block) for n in range(128)}
    expected.update({0x08010000: (0x08040000, 4096), 0x08011000: (0x08041000, 4096)})
    descriptors = []
    for ipa in (0x08010000, 0x08011000):
        table = address
        for shift in (30, 21, 12):
            desc = int.from_bytes(memory.bytes(table + 8 * ((ipa >> shift) & 511), 8), "little")
            if desc & 3 != 3:
                break
            table = desc & native.DESC_ADDRESS
        descriptors.append(desc)
    return {"exact": leaves == expected, "leaf_count": len(leaves), "gicv_descriptors": descriptors,
            "device_rw_xn": all(d & 3 == 3 and (d >> 2) & 15 == 0 and (d >> 6) & 3 == 3
                                and d & (1 << 10) and d & (1 << 54) for d in descriptors)}


def observations(trial, package):
    lines = (trial/"hosted-serial.log").read_bytes().decode("utf-8", errors="replace").splitlines()
    metrics = {}
    for line in lines:
        m = re.fullmatch(r"HOST (PSCI FUNCTION|PSCI ELR|PSCI SPSR|VTIMER PHYSICAL|VTIMER INJECTED|VTIMER EOI) (0x[0-9a-fA-F]+)", line)
        if m:
            metrics[m[1]] = int(m[2], 16)
    first_el0 = None
    events = {
        "gic_acknowledge_irq cpu 0 acknowledged irq 27": "physical_ack_27",
        "gic_acknowledge_irq vcpu 0 acknowledged irq 27": "guest_ack_27",
        "gic_cpu_read vcpu 0 iface read at 0x0000000c: 0x0000001b": "guest_iar_27",
        "gic_cpu_write vcpu 0 iface write at 0x00000010 0x0000001b": "guest_eoir_27",
        "gic_acknowledge_irq cpu 0 acknowledged irq 25": "maintenance_ack_25",
    }
    gic = dict.fromkeys(events.values(), 0)
    with (trial/"exceptions.log").open(errors="replace") as trace:
        for line in trace:
            if first_el0 is None:
                m = re.search(r"Exception return from AArch64 EL1 to AArch64 EL0 PC 0x([0-9a-fA-F]+)", line)
                if m:
                    first_el0 = int(m[1], 16)
            event = events.get(line.rstrip())
            if event:
                gic[event] += 1
    with (package/"busybox.static").open("rb") as busybox:
        header = busybox.read(64)
    entry = struct.unpack_from("<Q", header, 24)[0]
    return {"host": metrics, "qemu_first_guest_el0_pc": first_el0, "busybox_pie_entry": entry,
            "entry_page_offset_matches": first_el0 is not None and first_el0 % 4096 == entry % 4096,
            "qemu_gic_events": gic}


def check(boot, host_symbols, fixture, trial):
    c = boot["console"]
    if not (c["linux_earlycon"] and c["fresh_kernel_command_line"] and c["real_tty_console"] and
            c["pid1"] and c["pid1_challenge"] and c["pid1_requested_off"]):
        raise ValueError(f"hosted userspace incomplete: {c}")
    raw = (trial/"hosted-serial.log").read_bytes().splitlines()
    guest = b"\n".join(s[6:] for s in raw if s.startswith(b"GUEST ")) + b"\n"
    load_tool("jnox_direct_linux", Path(fixture)/"baseline.py").observe(guest, boot["challenge"])
    if c["host_diagnostic"] != "HOST LINUX POWERED OFF" or c["terminal_el"] != 2 or c["terminal_pc"] not in (
            host_symbols["hv_halt"], host_symbols["hv_halt"] + 4):
        raise ValueError("guest shutdown did not leave the JNOX host parked at EL2")
    device_map = boot["entry"]["stage2_map"]
    if not device_map["exact"] or not device_map["device_rw_xn"]:
        raise ValueError(f"stage-2 RAM and virtual CPU interface mappings differ: {device_map}")
    d = boot["devices"]
    counters = d["host"]
    if not (counters["PSCI FUNCTION"] == 0x84000008 and counters["PSCI SPSR"] & 15 == 5 and
            2 <= counters["VTIMER EOI"] <= counters["VTIMER INJECTED"] <= counters["VTIMER PHYSICAL"]):
        raise ValueError(f"missing guest timer or PSCI shutdown evidence: {counters}")
    if not d["entry_page_offset_matches"]:
        raise ValueError(f"first EL0 return did not match the pinned BusyBox PIE entry offset: {d}")
    gic = d["qemu_gic_events"]
    if not (gic["physical_ack_27"] == counters["VTIMER PHYSICAL"] and
            gic["guest_ack_27"] == gic["guest_iar_27"] and
            2 <= gic["guest_eoir_27"] <= gic["guest_iar_27"] <= counters["VTIMER INJECTED"] and
            gic["guest_eoir_27"] >= counters["VTIMER EOI"] and gic["maintenance_ack_25"] >= counters["VTIMER EOI"]):
        raise ValueError(f"QEMU GIC event counts differ from the guest and host observations: {gic}")


def replay(run, package, fixture):
    r = json.loads((run/"result.json").read_text())
    native = load_tool("native_observer", Path(__file__).resolve().parents[1]/"native-hypervisor/observe.py")
    host = run/"target/aarch64-unknown-none-softfloat/release/jnox-hypervisor"
    sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    if len(r["hosted"]) != 2 or len({b["challenge"] for b in r["hosted"]}) != 2 or sha(host) != r["host_sha256"]:
        raise ValueError("expected two distinct hosted challenges using the measured host")
    for i, boot in enumerate(r["hosted"], 1):
        trial = run/f"hosted-{i}"
        live = boot["entry"]["live_input_sha256"]
        if (sha(trial/"hosted-serial.log") != boot["serial_sha256"] or sha(trial/"guest.dtb") != live["guest.dtb"] or
                any(sha(package/name) != live[name] for name in ("Image", "initramfs.cpio"))):
            raise ValueError("saved capture or Linux image differs from the entry measurement")
        boot["devices"] = observations(trial, package)
        check(boot, native.symbols(host), fixture, trial)
        print(json.dumps({"boot": i, "qemu": boot["devices"]["qemu_gic_events"],
                          "trace_sha256": sha(trial/"exceptions.log")}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Replay two previously captured functional Linux boots without QEMU")
    for name in ("run", "package", "fixture"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    replay(args.run, args.package, args.fixture)
