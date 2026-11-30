"""Observe the functional one-vCPU Linux virtual interrupt and shutdown profile."""
import importlib.util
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
    virtual_irqs = 0
    with (trial/"exceptions.log").open(errors="replace") as trace:
        for line in trace:
            if first_el0 is None:
                m = re.search(r"Exception return from AArch64 EL1 to AArch64 EL0 PC 0x([0-9a-fA-F]+)", line)
                if m:
                    first_el0 = int(m[1], 16)
            if "[vIRQ]" in line:
                virtual_irqs += 1
    with (package/"busybox.static").open("rb") as busybox:
        header = busybox.read(64)
    entry = struct.unpack_from("<Q", header, 24)[0]
    return {"host": metrics, "qemu_first_guest_el0_pc": first_el0, "busybox_pie_entry": entry,
            "entry_page_offset_matches": first_el0 is not None and first_el0 % 4096 == entry % 4096,
            "qemu_virtual_irq_exceptions": virtual_irqs}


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
