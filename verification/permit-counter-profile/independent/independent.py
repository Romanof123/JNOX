"""Check a captured #514 guest directly from raw ELF symbols, page tables and serial.

Use: python -B independent.py LAB [RUN ...]. No guest, toolchain or network required.
"""
import argparse
import hashlib
import json
import re
import struct
import zlib
from pathlib import Path


SOURCE = "7c9a0d75a9d5a55d9402f1017a762793529e4212"
REFERENCE = 62_500_000
PROFILES = (REFERENCE, 1_000_000, 100_000, 10_000)
ROLES = ("sender", "receiver", "supervisor")
CALENDARS = {"arrival-before": (41,39), "arrival-same": (42,40), "arrival-after": (43,41)}
QEMU = "0a63468782d096485932acf6aa0a69d358b3e3a6f68f655e960e9f5e3fc578d8"
TREE = "ab8ebea6815d069e8391ca8b2c72ea5f518ce833"


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def single(items, reason):
    vals = list(items)
    need(len(vals) == 1, f"{reason} ({len(vals)} matches)")
    return vals[0]


def u64s(raw):
    return tuple(v[0] for v in struct.iter_unpack("<Q", raw))


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def elf_symbols(file):
    data = file.read_bytes()
    need(data[:6] == b"\x7fELF\x02\x01" and data[18:20] == b"\xb7\x00", "AArch64 ELF64 LE")
    start, = struct.unpack_from("<Q", data, 40)
    entsize, count = struct.unpack_from("<HH", data, 58)
    sections = [struct.unpack_from("<II4QII2Q", data, start+i*entsize) for i in range(count)]
    _, _, _, _, offset, size, strings, _, _, stride = single(
        (s for s in sections if s[1] == 2), "ELF SYMTAB")
    txt = sections[strings]
    names = data[txt[4]:txt[4]+txt[5]]
    result = {}
    for pos in range(offset, offset+size, stride):
        n, _, _, _, address, length = struct.unpack_from("<IBBHQQ", data, pos)
        if length:
            result[names[n:names.index(0, n)].decode()] = (address, length)
    return result


def timer_instructions(file):
    raw = file.read_bytes()
    start, = struct.unpack_from("<Q", raw, 40)
    width, count = struct.unpack_from("<HH", raw, 58)
    counts = {"read_hz":0,"read_counter":0,"write_hz":0}
    system = {0xd53be000:"read_hz", 0xd53be020:"read_counter", 0xd51be000:"write_hz"}
    for i in range(count):
        s = struct.unpack_from("<II4QII2Q",raw,start+i*width)
        if s[1] != 1 or not s[2] & 4:
            continue
        for (insn,) in struct.iter_unpack("<I",raw[s[4]:s[4]+s[5]]):
            label = system.get(insn & ~31)
            if label:
                counts[label] += 1
    need(counts["read_hz"] > 0 and counts["read_counter"] > 0 and counts["write_hz"] == 0,
         "architectural counter read/write sites in linked executable code")
    return counts


class Memory:
    def __init__(self, run, base, apps):
        self.ram = (run / "ram.bin").read_bytes()
        self.base = base
        self.kernel = elf_symbols(run / "kernel.elf")
        self.apps = [elf_symbols(apps / f"{role}.elf") for role in ROLES]
        addr, span = self.lookup("native_el0_mmu6SPACES")
        need(span % (4096*3) == 0 and addr % 4096 == 0, "three page-table roots")
        self.roots = [addr+i*span//3 for i in range(3)]

    def lookup(self, token):
        return single((info for name, info in self.kernel.items() if token in name), token)

    def physical(self, addr, length):
        offset = addr - self.base
        need(0 <= offset <= len(self.ram)-length, "physical address outside capture")
        return self.ram[offset:offset+length]

    def kernel_data(self, token):
        return self.physical(*self.lookup(token))

    def private(self, pid, name):
        va, length = self.apps[pid]["safety_"+name]
        raw = bytearray()
        while len(raw) < length:
            cur = va + len(raw)
            pa = self.roots[pid]
            for shift in (30, 21, 12):
                descriptor, = u64s(self.physical(pa + 8*((cur >> shift)&511), 8))
                need(descriptor & 3 == 3, f"unmapped {pid}:{name}")
                pa = descriptor & 0x0000fffffffff000
            offset = cur % 4096
            raw.extend(self.physical(pa+offset, min(length-len(raw), 4096-offset)))
        return bytes(raw)

    def table(self, pid, prefix, width):
        count, = u64s(self.private(pid, prefix+"_count"))
        raw = self.private(pid, prefix+"_rows")
        need(len(raw) >= count*width*8, "private table count")
        return list(struct.iter_unpack(f"<{width}Q", raw[:count*width*8]))


def timing(before, after, check, deadline):
    need(before <= after, "publication interval reversed")
    if before == after == check == deadline:
        return "exact"
    if check == deadline and before <= deadline <= after:
        return "inconclusive"
    return "disproven"


def audit(lab, run):
    launch = json.loads((run/"launch.json").read_bytes())
    receipt = json.loads((run/"session.json").read_bytes())
    manifest = json.loads((run/"manifest.json").read_bytes())
    hv = launch["argv"]
    hz, clock, policy = launch["requested_hz"], launch["clock"], launch["policy"]
    need(hz in PROFILES and policy in ("fifo", "rr") and clock in ("count0", "default"), "unrecognized profile")
    need(clock != "default" or hz == REFERENCE, "default clock reference only")
    need(hv.count("-cpu") == 1 and hv[hv.index("-cpu")+1] == f"cortex-a72,cntfrq={hz}"
         and hv[hv.index("-smp")+1] == "1" and hv[hv.index("-accel")+1] == "tcg,thread=single"
         and hv[hv.index("-machine")+1] == "virt-6.2,gic-version=2", "pre-reset CPU and machine arguments")
    need(hv.count("-icount") == int(clock == "count0")
         and (clock != "count0" or hv[hv.index("-icount")+1] == "shift=0,align=off,sleep=off"), "icount")
    case = launch["case"]
    need(launch["source_revision"] == manifest["commit"] == SOURCE and not manifest["tracked_changes"]
         and launch["source_tree"] == TREE and launch["qemu_sha256"] == QEMU
         and case in CALENDARS and case == manifest["safety_boundary"]["scenario"], "original guest, QEMU and workload")
    need(manifest["policy"] == policy and manifest["quantum_ticks"] == (hz//100 if policy == "rr" else None),
         "RR quantum 10 ms")
    need(manifest["loan_route"] == {"producer":0, "consumer":1}
         and [(s["slot"], s["priority"], s["argv"]) for s in manifest["slots"]]
         == [(i,p,["/bin/app",case]) for i,p in enumerate((7,6,4))], "normal role and loan selection")
    files = {"ram.bin", "uart.bin", "enable.bin", "kernel.elf", "manifest.json", "launch.json"}
    need(files <= set(receipt["hashes"]), "raw capture coverage")
    for key in files:
        need(sha((run/key).read_bytes()) == receipt["hashes"][key], f"captured {key} hash")
    need(receipt["marker"] == "EXIT" and receipt["qemu_returncode"] == 0, "capture completion")
    need(receipt["hashes"]["kernel.elf"] == manifest["kernel_elf_sha256"] == launch["kernel_sha256"], "kernel identity")
    serial = (run/"uart.bin").read_text(encoding="ascii").splitlines()
    def tagged(tag):
        return [tuple(map(int,line.split()[len(tag.split()):])) for line in serial if line.startswith(tag+" ")]
    need(serial.count("JNOX M1 BOOT") == 1 and tagged("NATIVE EL0 EXIT PID") == [(0,71),(1,72),(2,73)]
         and tagged("NATIVE SAFETY DROPPED") == [(0,)], "boot, normal exits and lossless safety journal")
    apps = lab/"cache"/"apps"
    for role, slot, tag in zip(ROLES, manifest["slots"], ("NATIVE EL0 ELF", "NATIVE EL0 PEER ELF", "NATIVE EL0 PEER2 ELF")):
        role_hash = sha((apps/f"{role}.elf").read_bytes())
        need(role_hash == launch["role_sha256"][role] == slot["elf_sha256"] and tag+" "+role_hash in serial, "ELF identity "+role)
    mem = Memory(run, launch["ram_base"], apps)
    instructions = timer_instructions(run/"kernel.elf")
    fixed = tagged("NATIVE FIXED EVENT")[0]
    need(len(fixed) == 21 and fixed[1:3] == (0,0) and
         fixed[18:] == ((hz//100,)*3 if policy == "rr" else (0,0,0)) and
         struct.unpack("<21Q", mem.kernel_data("10native_el09DECISIONS")[:168]) == fixed,
         "three original scheduler budgets in runtime RAM and UART")
    events = tagged("NATIVE SAFETY EVENT")
    need(u64s(mem.kernel_data("6safety4USED")) == (len(events),)
         and u64s(mem.kernel_data("6safety7DROPPED")) == (0,), "protected log retention")
    journal = mem.kernel_data("6safety3LOG")[:80*len(events)]
    need(list(struct.iter_unpack("<10Q", journal)) == events, "UART differs from raw RAM")
    kinds = lambda k: [(i,e) for i,e in enumerate(events) if e[0] == k]
    boot = single(kinds(1), "clock startup")[1]
    headers = [u64s(mem.private(i, role+"_header")) for i,role in enumerate(ROLES)]
    epoch = headers[0][2]
    need(all(h[:4] == (0x53465030+i,CALENDARS[case][0],epoch,hz) and not any(h[4:]) for i,h in enumerate(headers))
         and boot[2] == hz == u64s(mem.kernel_data("12CLOCK_DOMAIN"))[1] == receipt["guest_hz"],
         "architectural count frequency disagrees with raw role/clock-domain headers")
    sent = mem.table(0, "sender", 11)
    received = mem.table(1, "received", 20)
    supervisors = mem.table(2, "supervisor", 16)
    need(len(sent) == 5 and len(received) == 4, "number of ordinary grant operations")
    old_row, new_row = received[-2:]
    old = old_row[17]
    deadline = old + hz//50
    need(old == epoch + (20*hz)//1000 and old_row[5:7] == (0,0)
         and old_row[16:] == (3,old,1,2), "independently accepted seq3")
    ack = u64s(mem.private(1,"active_ack"))
    need(ack[:9] == (0x6c617374,3,0,1,3,old,1,1,0) and ack[10:] == (1,3,3,old), "pre-expiry seq3 enabled proof")
    need(any(s[7:] == (3,3,1,1,3,3,old,old,1) and s[2] <= sent[-2][1] for s in supervisors),
         "supervisor observed high before staging")
    need([r[7] for r in sent] == [epoch+ms*hz//1000 for ms in (0,10,20,39,39)]
         and sent[-1][0] == epoch+CALENDARS[case][1]*hz//1000, "wire issue and nominal publication targets in raw ticks")
    issue, handle = sent[-1][7:9]
    need(sent[-2][3:] == (1,0,1,4,issue,handle,0,0) and sent[-1][3:] == (2,0,1,4,issue,handle,0,0)
         and old < issue <= deadline < issue+hz//50, "staged next permit remains fresh")
    sender_bytes = mem.private(0,"sender_bytes")
    receiver_bytes = mem.private(1,"received_bytes")
    wire = receiver_bytes[3*44:4*44]
    need(sender_bytes[3*44:5*44] == wire*2 and struct.unpack("<BBHHHQQQIB3sI",wire)
         == (1,1,44,1,257,1,4,issue,20,1,bytes(3),zlib.crc32(wire[:40])), "actual CRC-valid complete frame")
    pub_i, pub = single(((i,e) for i,e in kinds(11) if e[4:] == (handle,0,1,1,4,issue)), "successful seq4 bracket")
    b,a = pub[2:4]
    need(issue <= b <= a <= pub[1], "publication readings and journal stamp")
    snap_i, snap = single(((i,e) for i,e in kinds(7) if e[2:4] == (handle,1)), "protected frame snapshot")
    need(struct.pack("<6Q",*snap[4:]) == wire+bytes(4), "kernel snapshot equals both protected user pages")
    commits = [e for _,e in kinds(5) if e[3:5] == (60,2)]
    need([(e[2],e[5:9]) for e in commits] == [(1,(0,1,n,epoch+ms*hz//1000)) for n,ms in ((1,0),(2,10),(3,20))],
         "three ordinary successful commits, and no later seq4 COMMIT")
    fault_i, fault = single(kinds(3),"one protected fault")
    c = fault[2]
    need(fault[3:6] == (1,3,old) and c >= deadline, "actual expiry of prior grant")
    decision_i, decision = single(((i,e) for i,e in kinds(12) if e[2:] == (c,1,1,3,old,0,1,1)),
                                  "authentic opening CHECK and fault transition")
    head = events[decision_i+1]
    need(head[:1] == (17,) and head[2:5] == (c,1,3) and head[8:] == (1,3)
         and events[decision_i+2][2:9] == (1,60,1,0,1,3,old), "same SVC 60 CHECK and observation")
    enqueue_i = single((i for i,e in kinds(6) if e[2:5] == (0,34,0) and e[6:8]==(handle,44)), "ordinary enqueue")
    dequeue_i = single((i for i,e in kinds(6) if e[2:5] == (1,35,0) and e[7:9]==(handle,44)), "ordinary dequeue")
    release_i = single((i for i,e in kinds(6) if e[2:5] == (1,36,0) and e[6]==handle), "ordinary release")
    need(pub_i < enqueue_i < snap_i < dequeue_i < release_i and decision_i+2 < snap_i, "actual service order")
    need(events[enqueue_i][5:9] == (1,handle,44,0) and events[dequeue_i][5:9] == (0,0,handle,44)
         and events[release_i][5:9] == (0,handle,0,44)
         and tagged("NATIVE LOAN STATE") == [(4,4,0,1,0,0,16,0)]
         and tagged("NATIVE LOAN PAGE") == [(i,0,0,0) for i in range(3)], "queue depletion and released pages")
    published_first = enqueue_i < fault_i
    need(published_first != (decision_i+2 < pub_i)
         and head[5:8] == ((1,handle,44) if published_first else (0,0,0)), "observed queue matches serialized order")
    rise, fall = kinds(2)
    need(rise[1][4:6] == (0,1) and fall[1][4:6] == (1,0)
         and rise[0] < fault_i < fall[0] < decision_i
         and rise[1][3] <= ack[9] < deadline <= c <= fall[1][2] <= fall[1][3] <= decision[1],
         "output high and real subsequent fall in the protected expiry operation")
    need(new_row[2] == handle and new_row[4:7] == (44,17,1<<63) and new_row[16:18] == (3,old),
         "private receipt of identical bytes and rejection without commit")
    need(all(s[7:] == (5,5,1,1,3,3,old,old,1) for s in supervisors[-2:])
         and mem.kernel_data("jnox_virtual_permit_enable") == (run/"enable.bin").read_bytes() == bytes(8),
         "retained old identity and terminal low output")
    return dict(run=run.name, hz=hz, clock=clock, policy=policy, case=case, quantum=manifest["quantum_ticks"],
                B=b, A=a, C=c, D=deadline, deviations=[b-deadline,a-deadline,c-deadline],
                equality=timing(b,a,c,deadline), tick_ns=10**9//hz, head=list(head[5:8]),
                order="published first" if published_first else "checked first", fall=list(fall[1][2:4]),
                rows=len(events), fixed_initial_budgets=list(fixed[18:]), system_register_sites=instructions,
                sha256_uart=sha((run/"uart.bin").read_bytes()), sha256_wire=sha(wire))


def main():
    parse = argparse.ArgumentParser(description=__doc__)
    parse.add_argument("lab", type=Path)
    parse.add_argument("runs", nargs="*")
    args = parse.parse_args()
    runs = ([args.lab/"runs"/name for name in args.runs] if args.runs else
            sorted({p.parent for p in (args.lab/"runs").glob("*/session.json")}))
    need(runs,"no completed raw captures")
    print(json.dumps([audit(args.lab, r) for r in runs], indent=2))


if __name__ == "__main__":
    main()
