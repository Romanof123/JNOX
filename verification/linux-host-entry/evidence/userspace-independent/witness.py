"""Offline independent observer for the stock #502 Linux userspace on JNOX."""
import argparse
from decimal import Decimal
import gzip
import hashlib
import json
from pathlib import Path
import secrets
import re
import shutil
import socket
import struct
import subprocess
import tarfile
import tempfile
import time

from debugger import Monitor, Remote, check

IMAGE = "4eb5c87867473f20f5ce5084c23f3dff587c84327f3fbba0cfe3157133c20c29"
CPIO = "ffadc8e8e3229fa7fe5a34dc3d0a437f05675cd0a359b7adec21bcddcdbb34f8"
BUSYBOX = "198f6f675a49ac734082e054b823d3e2e947180ca2f632852ae1c09e950fd676"
APK = "859ad147c29bf3c6d84a3ff84280aa5c94d890dc37ada31b072d099a8437f8e0"
ENTRY, DTB, RD = 0x40200000, 0x47e00000, 0x48000000
MASK = (1 << 64) - 1
PA_MASK = 0x0000fffffffff000


def sha(data):
    return hashlib.sha256(data).hexdigest()


def save(path, obj):
    path.write_text(json.dumps(obj, indent=2) + "\n")


def event(out, name, data):
    with (out / "events.jsonl").open("a") as f:
        f.write(json.dumps({"event": name, **data}) + "\n")


def unpack(r, addr, n):
    return int.from_bytes(r.read(addr & MASK, n), "little")


def kernel_symbols(apk):
    check(sha(apk.read_bytes()) == APK, "original Alpine package digest")
    with gzip.open(apk) as gz, tarfile.open(fileobj=gz, mode="r|", ignore_zeros=True) as ar:
        for entry in ar:
            if entry.name == "boot/System.map-6.18.65-0-virt":
                source = ar.extractfile(entry).read()
                break
        else:
            raise ValueError("Alpine System.map missing")
    result = {}
    for line in source.decode().splitlines():
        addr, _, sym = line.split(maxsplit=2)
        result.setdefault(sym, []).append(int(addr, 16))
    return result, sha(source)


def wait_pc(r, *addresses):
    addresses = sorted(set(addresses))
    for addr in addresses:
        check(r.request(f"Z1,{addr:x},4") == "OK", "hardware breakpoint")
    r.resume("c")
    pc = r.reg("PC")
    for addr in addresses:
        check(r.request(f"z1,{addr:x},4") == "OK", "remove breakpoint")
    check(pc in addresses, f"unexpected PC {pc:#x}")
    return pc


def expect_level(r, mode):
    check(r.reg("CPSR") & 15 == mode, f"expected PSTATE mode {mode}")


def stage2(r, m, out, host, operands):
    r.until(host["hv_guest_eret"])
    regs = r.regs("PC CPSR ELR_EL2 SPSR_EL2 HCR_EL2 VTTBR_EL2 VTCR_EL2")
    event(out, "el2-entry", regs)
    expect_level(r, 9)
    check(r.read(regs["PC"], 4) == bytes.fromhex("e0039fd6"), "EL2 ERET")
    check(regs["HCR_EL2"] & 1 and regs["ELR_EL2"] == ENTRY, "active host translation")
    vtcr = regs["VTCR_EL2"]
    check((vtcr & 63, vtcr >> 6 & 3, vtcr >> 14 & 3) == (25, 1, 0), "S2 walk geometry")
    root = regs["VTTBR_EL2"] & PA_MASK
    check(root == host["HV_STAGE2_ROOT"], "JNOX stage-2 root")
    leaves = {}

    def walk(table, level, start):
        size = 1 << (12 + 9 * (3-level))
        data = m.physical(table, 4096, f"s2-{table:x}.bin")
        for i, (desc,) in enumerate(struct.iter_unpack("<Q", data)):
            if desc & 1 == 0:
                continue
            ipa, pa = start + i * size, desc & PA_MASK
            if level < 3 and desc & 3 == 3:
                walk(pa, level + 1, ipa)
            else:
                check(desc & 3 == (3 if level == 3 else 1), "stage-2 leaf type")
                leaves[ipa] = (pa, size, desc)

    walk(root, 1, 0)
    expected = {0x40000000 + i * 0x200000: (0x50000000 + i * 0x200000, 0x200000)
                for i in range(128)}
    expected.update({0x08010000: (0x08040000, 4096), 0x08011000: (0x08041000, 4096)})
    save(out / "stage2.json", leaves)
    check({k: v[:2] for k,v in leaves.items()} == expected, "exhaustive GPA/PA mappings")
    for ipa, (_, _, desc) in leaves.items():
        check(desc & (1 << 10) and desc >> 6 & 3 == 3, "leaf access/AF")
        check((desc >> 2 & 15, bool(desc & (1 << 54))) ==
              ((0, True) if ipa < 0x40000000 else (15, False)), "leaf memory type and XN")
    r.until(ENTRY)
    expect_level(r, 5)
    boot = r.regs("PC CPSR X0 X1 X2 X3 SCTLR_EL1")
    check([boot[f"X{i}"] for i in range(4)] == [DTB, 0, 0, 0] and
          boot["CPSR"] & 0x3cf == 0x3c5 and boot["SCTLR_EL1"] & 1 == 0, "EL1 boot protocol")
    for ipa, (label, data) in operands.items():
        block = ipa & -0x200000
        live = m.physical(leaves[block][0] + ipa-block, len(data), f"live-{label}")
        check(live == data, f"live {label}")
        boot[label] = sha(live)
    event(out, "el1-entry", boot)


def timer_observation(r, out, symbols, image, controlled):
    base = symbols["_text"][0]
    # The first of the two Linux gic_handle_irq symbols is the GICv2 MMIO driver.
    gic = symbols["gic_handle_irq"][0]
    iar = gic + 0x38
    eoi_early = gic + 0x4c
    eoi_late = symbols["gic_eoi_irq"][0] + 0x14
    deactivate = symbols["gic_eoimode1_eoi_irq"][0] + 0x24
    count_store = symbols["handle_percpu_devid_irq"][0] + 0x34
    callback = symbols["arch_timer_handler_virt"][0]
    wfi = symbols["cpu_do_idle"][0] + 4
    expected = {iar: 0xb9400280, eoi_early: 0xb90012a0, eoi_late: 0xb9001001,
                deactivate: 0xb9000001, count_store: 0xb8226801,
                callback: 0xd53be322, wfi: 0xd503207f}
    for pc, word in expected.items():
        check(struct.unpack_from("<I", image, pc-base)[0] == word, "stock instruction offset")

    def read_iar():
        expect_level(r, 5)
        gicc = r.reg("X20") - 12
        check(unpack(r, iar, 4) == expected[iar], "actual GICv2 IAR read")
        r.resume("s")
        return gicc, r.reg("X0") & 1023

    def acknowledged():
        for _ in range(256):
            r.until(iar)
            gicc, intid = read_iar()
            if intid == 27:
                return gicc
        raise ValueError("timer PPI not acknowledged")

    def one(phase, gicc):
        data = {"phase": phase, "iar_pc": iar, "iar_intid": r.reg("X0") & 1023,
                "cpu_interface_va": gicc, "cntv_ctl": r.reg("CNTV_CTL_EL0"),
                "cntv_cval": r.reg("CNTV_CVAL_EL0")}
        event(out, "timer-ack", data)
        targets = {eoi_early, eoi_late, deactivate, callback, count_store, iar}
        for _ in range(12):
            pc = wait_pc(r, *targets)
            expect_level(r, 5)
            check(pc != iar, "new IRQ before completion of acknowledged PPI")
            check(unpack(r, pc, 4) == expected[pc], "actual Linux IRQ instruction")
            if pc in (eoi_early, eoi_late, deactivate):
                if pc == eoi_early:
                    addr, value = r.reg("X21")+16, r.reg("X0")
                elif pc == eoi_late:
                    addr, value = r.reg("X0")+16, r.reg("X1")
                else:
                    addr, value = r.reg("X0"), r.reg("X1")
                check(value & 1023 == 27 and addr == gicc + (0x1000 if pc == deactivate else 16),
                      "Linux guest completion register or interrupt ID")
                data[{eoi_early:"early_eoir", eoi_late:"eoir", deactivate:"dir"}[pc]] = [pc, addr, value]
            elif pc == count_store:
                ptr = (r.reg("X0") + r.reg("X2")) & MASK
                before, after = unpack(r, ptr, 4), r.reg("X1") & 0xffffffff
                check(after == before + 1, "Linux per-IRQ count increment")
                r.resume("s")
                check(unpack(r, ptr, 4) == after, "Linux per-IRQ count store")
                data.update(counter=ptr, before=before, after=after)
            else:
                data.update(callback=pc, linux_irq=r.reg("X0"), callback_ctl=r.reg("CNTV_CTL_EL0"))
                check(data["callback_ctl"] & 5 == 5, "guest virtual timer enabled and expired")
            if pc != count_store:
                r.resume("s")
            if "callback" in data and "after" in data and ("eoir" in data or
                    "early_eoir" in data and "dir" in data):
                event(out, "timer-complete", data)
                return data
        raise ValueError("missing Linux count, callback, EOIR or split DIR")

    first = one("first", acknowledged())
    if not controlled:
        second = one("repeat", acknowledged())
        check(second["counter"] == first["counter"] and second["before"] >= first["after"], "repeat timer delivery")
        return
    # The control boot's only sleep applet executes this syscall for exactly one second.
    nanosleep = symbols["__arm64_sys_nanosleep"][0]
    which = wait_pc(r, nanosleep, symbols["__arm64_sys_clock_nanosleep"][0])
    sleep = syscall_frame(r)
    sec, ns = struct.unpack("<qq", r.read(sleep["x0" if which == nanosleep else "x2"], 16))
    check(sleep["x8"] == (101 if which == nanosleep else 115) and (sec, ns) == (1, 0),
          "BusyBox one-second sleep request")
    event(out, "guest-sleep-start", {**sleep, "seconds":sec,"nanoseconds":ns})
    r.until(wfi)
    idle = r.regs("PC CPSR CNTV_CTL_EL0 CNTV_CVAL_EL0 X30")
    idle["count"] = unpack(r, first["counter"], 4)
    check(unpack(r, wfi, 4) == expected[wfi] and idle["CNTV_CTL_EL0"] & 3 == 1,
          "stock WFI with enabled unmasked guest timer")
    event(out, "guest-wfi", idle)
    next_pc = wait_pc(r, wfi+4, iar)
    def record_resume():
        expect_level(r, 5)
        resumed = r.regs("PC CPSR CNTV_CTL_EL0 CNTV_CVAL_EL0")
        resumed["count"] = unpack(r, first["counter"], 4)
        event(out, "guest-idle-resumed", resumed)
    if next_pc == wfi + 4:
        record_resume()
        check(wait_pc(r, wfi, iar) == iar, "another WFI before the IRQ")
    gicc, intid = read_iar()
    check(intid == 27, "first IRQ at idle wake was PPI27")
    second = one("after-wfi", gicc)
    check(second["counter"] == first["counter"] and second["before"] == idle["count"]
          and second["cntv_cval"] == idle["CNTV_CVAL_EL0"], "same programmed timer and count across idle")
    if next_pc == iar:
        check(wait_pc(r, wfi, wfi+4) == wfi+4, "new WFI before the original idle returned")
        record_resume()
    r.until(sleep["pc"])
    expect_level(r, 0)
    check(r.reg("X0") == 0, "sleep returned success to EL0")
    event(out, "guest-sleep-return", r.regs("PC CPSR X0"))


def syscall_frame(r):
    expect_level(r, 5)
    addr = r.reg("X0")
    regs = struct.unpack("<34Q", r.read(addr, 34*8))
    check(regs[33] & 15 == 0, "EL0 syscall frame")
    return {"task": r.reg("SP_EL0"), "pc": regs[32], "pstate": regs[33],
            "x0": regs[0], "x1": regs[1], "x2": regs[2], "x8": regs[8]}


def user_code(r, busybox, pc):
    live = r.read(pc-32, 96)
    idx = busybox.find(live)
    check(idx >= 0 and busybox.find(live, idx+1) == -1, "unique BusyBox EL0 instructions")
    phoff = struct.unpack_from("<Q", busybox, 32)[0]
    entsize, count = struct.unpack_from("<HH", busybox, 54)
    for i in range(count):
        kind, flags, off, va, _, size, _, _ = struct.unpack_from("<II6Q", busybox, phoff+i*entsize)
        if kind == 1 and flags & 1 and off <= idx and idx+len(live) <= off+size:
            check(unpack(r, pc-4, 4) == 0xd4000001, "AArch64 SVC #0")
            return {"elf_offset": idx, "load_bias": pc-32-(va+idx-off), "instructions": live.hex()}
    raise ValueError("EL0 sample outside executable BusyBox PT_LOAD")


def userspace(r, out, symbols, busybox, challenge):
    getpid, write, writev, reboot = [symbols["__arm64_sys_"+s][0] for s in ("getpid","write","writev","reboot")]
    for _ in range(12):
        r.until(getpid)
        frame = syscall_frame(r)
        check(frame["x8"] == 172, "AArch64 getpid syscall")
        r.until(frame["pc"])
        expect_level(r, 0)
        if r.reg("X0") == 1:
            event(out, "pid1-el0", {**frame, "pid": 1, **user_code(r, busybox, frame["pc"])})
            break
    else:
        raise ValueError("EL0 PID 1 not observed")
    pid1 = frame["task"]
    output = bytearray()
    for _ in range(256):
        pc = wait_pc(r, write, writev, reboot)
        frame = syscall_frame(r)
        if pc == reboot:
            check(frame["task"] == pid1 and frame["x8"] == 142, "PID1 reboot syscall")
            check([frame[k] & 0xffffffff for k in ("x0","x1","x2")] ==
                  [0xfee1dead, 0x28121969, 0x4321fedc], "Linux power-off magic and command")
            event(out, "pid1-reboot", frame)
            break
        if frame["task"] != pid1 or frame["x0"] != 1:
            r.resume("s")
            continue
        r.until(frame["pc"])
        expect_level(r, 0)
        count = r.reg("X0")
        if pc == write:
            check(count <= frame["x2"] and count <= 32768, "PID1 write length")
            data = r.read(frame["x1"], count) if count else b""
        else:
            check(frame["x2"] <= 16 and count <= 32768, "PID1 writev length")
            data = bytearray()
            for off in range(frame["x2"]):
                ptr, n = struct.unpack("<QQ", r.read(frame["x1"] + 16*off, 16))
                n = min(n, count-len(data))
                if n:
                    data += r.read(ptr, n)
            check(len(data) == count, "PID1 writev bytes")
        output.extend(data)
        event(out, "pid1-stdout", {**frame, "returned_bytes": count, "bytes_hex": data.hex()})
    else:
        raise ValueError("missing PID1 poweroff syscall")
    (out / "pid1-stdout.bin").write_bytes(output)
    validate_lines(bytes(output).splitlines(), challenge)


def validate_lines(lines, challenge):
    digest = sha(challenge.encode())
    wanted = [b"JNOX_LINUX_INIT pid=1", b"JNOX_LINUX_INIT machine=aarch64 release=6.18.65-0-virt",
              ("JNOX_LINUX_INIT command=sha256sum result="+digest).encode(),
              b"JNOX_LINUX_INIT action=poweroff"]
    check([line for line in lines if line.startswith(b"JNOX_LINUX_INIT ")] == wanted,
          "exact ordered guest PID1 outputs and challenge")
    return digest


def poweroff(r, m, out, host, symbols):
    r.until(symbols["psci_sys_poweroff"][0])
    hvcall = symbols["__arm_smccc_hvc"][0] + 4
    r.until(hvcall)
    expect_level(r, 5)
    check(unpack(r, hvcall, 4) == 0xd4000002 and r.reg("X0") == 0x84000008,
          "stock Linux EL1 PSCI SYSTEM_OFF HVC #0")
    event(out, "el1-psci-hvc", r.regs("PC CPSR X0 X30"))
    r.until(host["hv_lower_sync"])
    trap = r.regs("PC CPSR ELR_EL2 SPSR_EL2 ESR_EL2 X0")
    event(out, "el2-psci-trap", trap)
    check(trap["CPSR"] & 15 == 9 and trap["SPSR_EL2"] & 15 == 5 and
          trap["ELR_EL2"] == hvcall+4 and trap["ESR_EL2"] >> 26 == 0x16 and
          trap["ESR_EL2"] & 65535 == 0 and trap["X0"] == 0x84000008, "matching EL2 HVC")
    r.until(host["hv_return_to_host"])
    expect_level(r, 9)
    event(out, "host-return", r.regs("PC CPSR"))
    r.until(host["hv_halt"])
    expect_level(r, 9)
    check(r.read(host["hv_halt"], 8) == bytes.fromhex("5f2003d5ffffff17"), "JNOX WFE/back-branch")
    check(m.request("query-status")["running"] is False, "QMP stopped at real JNOX EL2")
    event(out, "host-park", r.regs("PC CPSR VBAR_EL2"))


def launch(a, name, symbols, host, inputs, debug, controlled=False, rejected=False):
    out = a.out / name
    out.mkdir()
    challenge = secrets.token_hex(16)
    initrd_end = RD + len(inputs["cpio"])
    source = a.dts.read_text().replace("@CHALLENGE@", challenge).replace("@INITRD_END@", hex(initrd_end+int(rejected)))
    if controlled:
        # CONFIG_RANDOMIZE_BASE=n on this Image. Linux forwards the unrecognized
        # bare nokaslr token to PID1, where sh would interpret it as a filename.
        source = source.replace("rdinit=/init nokaslr", "rdinit=/bin/sh")
        cmd = ("/bin/busybox mount -t proc proc /proc; read before rest </proc/uptime; "
               "echo JNOX_SLEEP_BEGIN $before; /bin/busybox sleep 1; read after rest </proc/uptime; "
               "echo JNOX_SLEEP_END $after; /bin/busybox umount /proc; exec /init")
        source = source.replace(challenge + '"', challenge + ' -- -c \\"'+cmd+'\\""')
    check(challenge in source and "@"+"CHALLENGE@" not in source, "challenge in fresh FDT")
    (out / "guest.dts").write_text(source)
    dtb = out / "guest.dtb"
    subprocess.run(["dtc", "-I", "dts", "-O", "dtb", "-o", dtb, out / "guest.dts"], check=True)
    with tempfile.TemporaryDirectory(prefix="userspace501-") as tmp:
        t = Path(tmp)
        args = ["qemu-system-aarch64", "-machine", "virt,virtualization=on,gic-version=2", "-cpu", "cortex-a72",
                "-m", "512M", "-smp", "1", "-accel", "tcg", "-nodefaults", "-nic", "none", "-display", "none",
                "-monitor", "none", "-serial", "file:"+str(out/"serial.log"), "-S",
                "-gdb", f"unix:{t/'rsp'},server=on,wait=off", "-qmp", f"unix:{t/'qmp'},server=on,wait=off",
                "-kernel", str(a.host)]
        for label, path in (("image", a.package/"Image"), ("initrd", a.package/"initramfs.cpio"), ("dtb", dtb)):
            args += ["-fw_cfg", f"name=opt/org.jnox/linux-{label},file={path}"]
        save(out/"launch.json", {"argv": args, "challenge": challenge, "debug": debug, "dtb": sha(dtb.read_bytes())})
        with (out/"qemu.stderr").open("wb") as err:
            proc = subprocess.Popen(args, stderr=err, stdout=subprocess.DEVNULL)
            try:
                with socket.socket(socket.AF_UNIX) as gs, socket.socket(socket.AF_UNIX) as qs:
                    for s, path in ((gs,t/"rsp"), (qs,t/"qmp")):
                        s.settimeout(55)
                        for _ in range(300):
                            if path.exists():
                                break
                            check(proc.poll() is None, "VM exited before debugger connect")
                            time.sleep(.02)
                        s.connect(str(path))
                    r, m = Remote(gs), Monitor(qs, out)
                    if rejected:
                        check(wait_pc(r,host["hv_guest_eret"],host["hv_halt"]) == host["hv_halt"],
                              "inconsistent declared initrd end rejected before EL1 entry")
                        expect_level(r, 9)
                        serial = (out/"serial.log").read_bytes()
                        check(b"HOST REJECT LINUX DTB" in serial and b"GUEST " not in serial
                              and b"HOST LINUX EL1 ENTER" not in serial, "boot layout rejection")
                        result = {"declared_end":initrd_end+1,"operand_end":initrd_end,"serial":sha(serial),
                                  "registers":r.regs("PC CPSR HCR_EL2"),"rejected_before_entry":True}
                        save(out/"result.json", result)
                        return result
                    if debug:
                        stage2(r,m,out,host,{ENTRY:("Image",inputs["Image"]), DTB:("dtb",dtb.read_bytes()),
                                              RD:("initramfs",inputs["cpio"])})
                        timer_observation(r,out,symbols,inputs["Image"],controlled)
                        if not controlled:
                            userspace(r,out,symbols,inputs["busybox"],challenge)
                    poweroff(r,m,out,host,symbols)
                    gs.close()
                    m.request("cont")
                    time.sleep(.12)
                    check(m.request("query-status")["running"] and proc.poll() is None, "QEMU and host still live")
                    m.request("stop")
                    hmp = m.request("human-monitor-command", **{"command-line":"info registers"})
                    (out/"final-registers.txt").write_text(hmp)
                    actual = int(re.search(r"\bPC=([0-9a-fA-F]+)", hmp)[1], 16)
                    check(actual in {host["hv_halt"], host["hv_halt"]+4} and "EL2h" in hmp, "surviving EL2 host")
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
    serial = (out/"serial.log").read_bytes()
    guest = [l[6:] for l in serial.splitlines() if l.startswith(b"GUEST ")]
    check(any(b"ttyAMA0" in s and (b"console enabled" in s or b"] enabled" in s) for s in guest), "Linux ttyAMA0")
    check(any(b"ttyAMA0" in s and b"PL011" in s for s in guest), "real Linux PL011 probe")
    check(any(b"Kernel command line:" in s and challenge.encode() in s for s in guest), "fresh Linux cmdline")
    check(any(b"Power down" in s for s in guest), "Linux power down")
    result = {"challenge":challenge, "response":validate_lines(guest,challenge), "serial":sha(serial)}
    if controlled:
        def uptime(label):
            values = [line.split()[-1] for line in guest if line.startswith(label+b" ")]
            check(len(values) == 1, "one procfs observation")
            return Decimal(values[0].decode())
        start, end = uptime(b"JNOX_SLEEP_BEGIN"), uptime(b"JNOX_SLEEP_END")
        check(end-start >= 1, "at least one second elapsed in guest time")
        result.update(uptime_start=str(start), uptime_end=str(end), uptime_elapsed=str(end-start))
    save(out / "result.json", result)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("host","package","dts","apk","out"):
        p.add_argument("--"+arg, type=Path, required=True)
    args = p.parse_args()
    for field in vars(args):
        setattr(args, field, getattr(args, field).resolve())
    args.out.mkdir()
    inputs = {k:(args.package/f).read_bytes() for k,f in (("Image","Image"),("cpio","initramfs.cpio"),
                                                          ("busybox","busybox.static"))}
    check([sha(inputs[k]) for k in ("Image","cpio","busybox")] == [IMAGE,CPIO,BUSYBOX], "#502 operands")
    symbols, symbol_hash = kernel_symbols(args.apk)
    nm = subprocess.check_output(["llvm-nm","-n",args.host],text=True)
    host = {row[2]:int(row[0],16) for l in nm.splitlines() if len(row:=l.split()) == 3}
    save(args.out/"inputs.json", {"Image":IMAGE,"initramfs":CPIO,"busybox":BUSYBOX,"apk":APK,"System.map":symbol_hash,
                                  "host":sha(args.host.read_bytes()),"qemu":sha(Path(shutil.which("qemu-system-aarch64")).read_bytes()),
                                  "qemu-version": subprocess.check_output(["qemu-system-aarch64","--version"],text=True).splitlines()[0]})
    first = launch(args,"instrumented",symbols,host,inputs,True)
    second = launch(args,"repeat",symbols,host,inputs,False)
    check(first["challenge"] != second["challenge"] and first["response"] != sha(second["challenge"].encode())
          and second["response"] != sha(first["challenge"].encode()), "swapped challenge control")
    save(args.out/"pair.json", {"boots":[first,second],"swapped_challenges_rejected":True})
    launch(args,"controlled-sleep",symbols,host,inputs,True,controlled=True)
    launch(args,"rejected-layout",symbols,host,inputs,False,rejected=True)


if __name__ == "__main__":
    main()
