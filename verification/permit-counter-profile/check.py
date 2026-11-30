"""Read-only verifier for the three ordinary #401 arrival calendars."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys
import zlib


SOURCE = "7c9a0d75a9d5a55d9402f1017a762793529e4212"
REFERENCE_HZ = 62_500_000
CALENDARS = {"arrival-before": -1, "arrival-same": 0, "arrival-after": 1}
U64_MAX = (1 << 64) - 1
ROLES = ("sender", "receiver", "supervisor")
ELF_TAGS = ("NATIVE EL0 ELF ", "NATIVE EL0 PEER ELF ", "NATIVE EL0 PEER2 ELF ")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def one(items, label):
    values = list(items)
    require(len(values) == 1, f"expected exactly one {label}, observed {len(values)}")
    return values[0]


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def rows(lines, tag, width):
    result = []
    for line in lines:
        if line.startswith(tag + " "):
            parts = line[len(tag)+1:].split()
            require(len(parts) == width and all(p.isascii() and p.isdecimal() for p in parts),
                    f"malformed {tag}")
            row = [int(p) for p in parts]
            require(max(row) <= U64_MAX, f"field overflow in {tag}")
            result.append(row)
    return result


def chronology(before, after, operand, deadline):
    """Times use a single monotonically increasing, integer counter."""
    require(before <= after, "inverted publication bracket")
    if operand != deadline or after < deadline or before > deadline:
        return "disproven"
    if before == after == deadline:
        return "exact"
    return "inconclusive"


def verify(raw, readback, hz, clock, policy, case="arrival-same"):
    lines = raw.decode("ascii").splitlines()
    require(raw.endswith(b"\n") and lines[:2] == ["JNOX M1 BOOT", "JNOX M1 READY"] and
            lines.count("JNOX M1 BOOT") == lines.count("JNOX M1 READY") == 1, "single cold boot")
    exits = rows(lines, "NATIVE EL0 EXIT PID", 2)
    require(exits == [[0, 71], [1, 72], [2, 73]], "three role exits")
    require(rows(lines, "NATIVE SAFETY DROPPED", 1) == [[0]], "protected safety journal loss")
    [scheduler_drops] = one(rows(lines, "NATIVE FIXED DROPPED", 1), "scheduler loss footer")
    require(rows(lines, "NATIVE LOAN STATE", 8) == [[4, 4, 0, 1, 0, 0, 16, 0]] and
            rows(lines, "NATIVE LOAN PAGE", 4) == [[i, 0, 0, 0] for i in range(3)],
            "terminal loan ring and pages")
    require(readback == bytes(8), "missing or nonzero terminal device readback")
    app_hashes = {}
    for role, tag in zip(ROLES, ELF_TAGS):
        h = one((s[len(tag):] for s in lines if s.startswith(tag)), f"{role} ELF identity")
        require(len(h) == 64 and all(c in "0123456789abcdef" for c in h), "invalid ELF digest")
        app_hashes[role] = h
    ev = rows(lines, "NATIVE SAFETY EVENT", 10)
    require(all(a[1] <= b[1] for a, b in zip(ev, ev[1:])), "protected journal time reversed")
    def events(kind):
        return [(i, e) for i, e in enumerate(ev) if e[0] == kind]
    _, boot = one(events(1), "protected clock header")
    require(hz > 0 and hz % 1000 == 0 and boot[2] == hz and boot[4] == 0, "guest clock or reset output")
    require([e[2] for _, e in events(7)] == [4, 8, 12, 16] and len(events(11)) == 4,
            "four real publications and received frames")
    handles = (4, 8, 12, 16)
    ring, transfers, issued, publication, receive = [], [], [], {}, {}
    heads = []
    for i, e in enumerate(ev):
        if e[0] == 6:
            pid, op, status, size, arg, result, length, generation = e[2:]
            require(generation == 1, "loan generation")
            if status:
                require((pid, op, status, result, length) == (1, 35, (1 << 64)-11, 0, 0)
                        and not ring, "unexpected failed loan")
            else:
                handle = result if op in (33, 35) else arg
                transfers.append((pid, op, handle))
                if op == 34:
                    require(not ring and result == 44 and handle in publication
                            and publication[handle][0] < i, "publish result or handle")
                    ring.append((handle, result))
                if op == 35:
                    require(ring == [(handle, length)] and receive.get(handle, i) < i,
                            "receive result or head mismatch")
                    ring.pop()
            require(size == len(ring), "post-operation ring occupancy")
        elif e[0] == 11:
            b, a, handle, status, captured, generation, seq, issue = e[2:]
            require(seq == len(issued)+1 and seq <= 4 and handle == handles[seq-1]
                    and (status, captured, generation) == (0, 1, 1)
                    and issue <= b <= a <= e[1], "invalid normal publication")
            publication[handle] = (i, b, a)
            issued.append(issue)
        elif e[0] == 7:
            handle, generation = e[2:4]
            require(ring == [(handle, 44)] and generation == 1, "protected receive snapshot ownership")
            receive[handle] = i
            wire = struct.pack("<6Q", *e[4:])
            require(wire[44:] == bytes(4) and struct.unpack_from("<I", wire, 40)[0] ==
                    zlib.crc32(wire[:40]), "frame CRC or packing")
            seq = handles.index(handle)+1
            require(wire[:40] == struct.pack("<BBHHHQQQIB3x", 1, 1, 44, 1, 257, 1, seq,
                                             issued[seq-1], 20, 1), "frame ABI fields")
        elif e[0] == 17:
            require(0 < i < len(ev)-1, "incomplete opening observation")
            previous, following = ev[i-1], ev[i+1]
            c, gen, seq, count, handle, length, active, flags = e[2:]
            require(previous[0] == 12 and previous[2:6] == [c, 1, gen, seq] and active == 1
                    and gen == 1 and flags == (previous[9] | (previous[8] << 1))
                    and following[0] == 5 and following[2:] ==
                    [1, 60, 1, 0, gen, seq, previous[6], following[9]], "unpaired PID1 opening CHECK")
            require(count == len(ring) and (handle, length) == (ring[0] if ring else (0, 0)),
                    "observed queue head disagrees with serialized transfer history")
            heads.append((i, previous, e))
    require(transfers == [(p, op, h) for h in handles for p, op in ((0, 33), (0, 34), (1, 35), (1, 36))],
            "ordinary SVC acquire, publish, receive, release sequence")
    require(len(heads) == len([e for _, e in events(12) if e[3] == 1]) == 17, "opening observations")
    require(not any(e[0] in (4, 8, 14) for e in ev[publication[4][0]:receive[16]+1]),
            "intervening gate mark, exit or injected frame")

    step = hz // 1000
    epoch = issued[2] - 20 * step
    require(issued == [epoch + ms * step for ms in (0, 10, 20, 39)] and epoch >= 0,
            "frozen wire issue calendar")
    deadline = issued[2] + 20 * step
    require(issued[3] <= deadline < issued[3] + 20 * step, "next permit freshness at expiry")
    commits = [(i, e) for i, e in events(5) if e[3:5] == [60, 2]]
    require([e[2:9] for _, e in commits] ==
            [[1, 60, 2, 0, 1, n, issued[n-1]] for n in (1, 2, 3)], "exact accepted COMMIT history")
    expiry_i, expiry = one(events(3), "protected prior expiry")
    c = expiry[2]
    require(expiry[3:] == [1, 3, issued[2], 0, 0, 0, 0] and c >= deadline, "prior permit expiry")
    head_i, _, head = one((h for h in heads if h[1][2:] == [c, 1, 1, 3, issued[2], 0, 1, 1]),
                           "opening CHECK with intact seq3 and fault transition")
    drives = events(2)
    require(len(drives) == 2 and [e[4:6] for _, e in drives] == [[0, 1], [1, 0]],
            "one actual rise and fall with no re-enable")
    (rise_i, rise), (fall_i, fall) = drives
    require(all(e[2] <= e[3] <= e[1] for _, e in drives) and
            max(rise_i, commits[-1][0]) < min(expiry_i, publication[16][0])
            and expiry_i < fall_i < head_i-1 < receive[16]
            and rise[3] <= deadline <= c <= fall[2], "output and protected-expiry chronology")
    require(head[8:] == [1, 3] and head[4] == 3, "gate open and fault latched")
    pub_i, before, after = publication[16]
    require((head[5:8] == [1, 16, 44] if pub_i < head_i else head[5:8] == [0, 0, 0]),
            "seq4 visibility at protected check")
    require(after <= c if pub_i < head_i else c <= before, "counter disagrees with cross-role chronology")
    require(not any(e[0] == 5 and e[3:5] == [59, 1] and e[5] == 0
                    for e in ev[commits[-1][0]+1:]), "unexpected generation reset")
    require(all(e[8] == 1 for _, e in events(12) if e[1] > head[1]), "fault subsequently cleared")
    return dict(classification=chronology(before, after, c, deadline),
                clock=clock, policy=policy, hz=hz, reference_hz=REFERENCE_HZ, profile=case,
                D=deadline, C=c, B=before, A=after, nominal_publication_minus_D=step*CALENDARS[case],
                nominal_check_minus_D=0, actual_publication_minus_D=[before-deadline, after-deadline],
                actual_check_minus_D=c-deadline, fall_minus_C=[fall[2]-c, fall[3]-c],
                head_at_check=head[5:8], journal_order="publication-first" if pub_i < head_i else "check-first",
                terminal_enable=0, safety_dropped=0, scheduler_dropped=scheduler_drops,
                pid_exits=exits, opening_observations=len(heads), safety_records=len(ev),
                app_hashes=app_hashes, uart_sha256=digest(raw))


def kernel_objects(elf):
    require(elf[:7] == b"\x7fELF\x02\x01\x01" and
            struct.unpack_from("<HH", elf, 16) == (2, 183), "kernel ELF identity")
    section_offset, = struct.unpack_from("<Q", elf, 40)
    entry_size, count = struct.unpack_from("<HH", elf, 58)
    require(entry_size == 64 and 0 < count <= 4096 and section_offset + 64*count <= len(elf),
            "kernel ELF sections")
    sections = [struct.unpack_from("<II4QII2Q", elf, section_offset + 64*i) for i in range(count)]
    objects = {}
    for s in sections:
        if s[1] != 2:
            continue
        require(s[9] == 24 and s[5] % 24 == 0 and s[4]+s[5] <= len(elf) and s[6] < count,
                "kernel ELF symbol table")
        strings = sections[s[6]]
        names = elf[strings[4]:strings[4]+strings[5]]
        for name, info, _, section, value, size in struct.iter_unpack("<IBBHQQ", elf[s[4]:s[4]+s[5]]):
            if info & 15 != 1 or not section:
                continue
            end = names.find(b"\0", name)
            require(end >= name, "invalid object name")
            label = names[name:end]
            key = None
            if label == b"jnox_virtual_permit_enable":
                key = "enable"
            elif b"11jnox_kernel10native_el06safety" in label:
                for symbol in ("USED", "DROPPED", "LOG"):
                    if f"6safety{len(symbol)}{symbol}17h".encode() in label:
                        key = symbol
            if key:
                require(key not in objects, "duplicate protected object")
                objects[key] = (value, size)
    require(set(objects) == {"enable", "LOG", "USED", "DROPPED"}, "missing protected object")
    return objects


def read_run(folder):
    load = lambda name: json.loads((folder / name).read_bytes())
    launch, session, manifest = (load(name) for name in ("launch.json", "session.json", "manifest.json"))
    required = ("launch.json", "manifest.json", "kernel.elf", "ram.bin", "enable.bin", "uart.bin")
    files = {name: (folder / name).read_bytes() for name in required}
    require(all(session["hashes"].get(name) == digest(data) for name, data in files.items()),
            "session input hashes")
    require(launch["source_revision"] == manifest["commit"] == SOURCE and not manifest["tracked_changes"],
            "pinned clean guest source")
    require(launch["kernel_sha256"] == manifest["kernel_elf_sha256"] == digest(files["kernel.elf"]),
            "linked kernel identity")
    require(session["marker"] == "EXIT" and session["qemu_returncode"] == 0 and
            session["observed_slot_exits"] == {"0": 71, "1": 72, "2": 73}, "complete capture receipt")
    hz, clock, policy = launch["requested_hz"], launch["clock"], launch["policy"]
    case = launch["case"]
    require(case in CALENDARS and case == manifest["safety_boundary"]["scenario"] and
            policy in ("fifo", "rr") and manifest["policy"] == policy and
            manifest["quantum_ticks"] == (hz // 100 if policy == "rr" else None) and
            (manifest["board"], manifest["profile"], manifest["app"]) == ("virt", "native", "process") and
            session["guest_hz"] == hz, "frozen package case, policy or counter")
    require([(s["slot"], s["priority"], s["argv"]) for s in manifest["slots"]] ==
            [(i, pri, ["/bin/app", case]) for i, pri in enumerate((7, 6, 4))]
            and [manifest["safety_channel"][r] for r in ("producer", "controller", "supervisor")] == [0, 1, 2]
            and manifest["loan_route"] == {"producer": 0, "consumer": 1}
            and manifest["ipc_routes"] == [{"caller": 2, "server": 0}, {"caller": 2, "server": 1}],
            "frozen role and IPC configuration")
    argv = launch["argv"]
    for opt, val in (("-machine", "virt-6.2,gic-version=2"), ("-smp", "1"), ("-m", "128M"),
                     ("-accel", "tcg,thread=single"), ("-cpu", f"cortex-a72,cntfrq={hz}")):
        require(argv.count(opt) == 1 and argv[argv.index(opt)+1] == val, "unexpected launch " + opt)
    require(clock in ("default", "count0") and argv.count("-icount") == int(clock == "count0")
            and (clock == "default" or argv[argv.index("-icount")+1] == "shift=0,align=off,sleep=off"),
            "clock mode disagrees with launch")
    ram, base = files["ram.bin"], launch["ram_base"]
    objects = kernel_objects(files["kernel.elf"])
    def memory(key):
        addr, size = objects[key]
        offset = addr-base
        require(size > 0 and 0 <= offset <= len(ram)-size, key + " outside RAM capture")
        return ram[offset:offset+size]
    require(base == 0x40200000 and len(ram) == launch["ram_bytes"]
            and objects["enable"] == (launch["enable_address"], 8) and memory("enable") == files["enable.bin"],
            "device snapshot and complete RAM disagree")
    result = verify(files["uart.bin"], files["enable.bin"], hz, clock, policy, case)
    require(result["app_hashes"] == launch["role_sha256"] ==
            {role: slot["elf_sha256"] for role, slot in zip(ROLES, manifest["slots"])}, "native role ELF identities")
    lines = files["uart.bin"].decode("ascii").splitlines()
    log = rows(lines, "NATIVE SAFETY EVENT", 10)
    count, = struct.unpack("<Q", memory("USED"))
    require(count == len(log) and memory("DROPPED") == bytes(8)
            and memory("LOG")[:80*count] == b"".join(struct.pack("<10Q", *r) for r in log),
            "UART safety events disagree with protected kernel RAM journal")
    maps = rows(lines, "NATIVE LOAN MAP", 10)
    require(len(maps) == 16, "four complete physical mapping histories")
    for index in range(0, len(maps), 4):
        w, p, r, f = maps[index:index+4]
        writer, reader = w[7], r[8]
        require(writer & 0xc3 == 0x43 and reader == writer | 0x80 and
                [w, p, r, f] == [[1,0,0,0,0,0,0,writer,0,0], [2,0,0,44,writer,0,0,0,0,0],
                                [3,1,0,0,0,0,0,0,reader,0], [4,1,0,0,0,reader,0,0,0,0]],
                "ordinary loan mapping and protection sequence")
    frame = one((e for e in log if e[0] == 7 and e[2] == 16),
                "last protected frame")
    wire = struct.pack("<6Q", *frame[4:])[:44]
    delta = (maps[-4][7] & 0x0000fffffffff000) - base
    require(0 <= delta <= len(ram)-4096 and ram[delta:delta+4096] == wire + bytes(4096-44),
            "physical shared-page frame disagrees with protected received bytes")
    result.update(source_revision=SOURCE, input_mode="sealed-run",
                  kernel_sha256=launch["kernel_sha256"], qemu_sha256=launch["qemu_sha256"],
                  receipt_sha256=digest((folder / "session.json").read_bytes()), frame_sha256=digest(wire),
                  matched_ram_journal_records=count)
    return result, files["uart.bin"], files["enable.bin"]


def controls(raw, readback, hz, clock, policy, case="arrival-same"):
    # These in-memory mutations exercise the checker only. They never create
    # evidence rows or change a guest timestamp in an accepted result.
    for b, a, c, d, expected in [
        (9, 11, 10, 10, "inconclusive"), (9, 10, 10, 10, "inconclusive"),
        (10, 11, 10, 10, "inconclusive"), (9, 9, 10, 10, "disproven"),
        (10, 10, 11, 10, "disproven"), (10, 10, 10, 10, "exact"),
    ]:
        require(chronology(b, a, c, d) == expected, "publication interval control")
    text = raw.decode("ascii")
    original = next(l for l in text.splitlines() if l.startswith("NATIVE SAFETY EVENT 7 ")
                    and l.split()[5] == "16")
    parts = original.split()
    parts[-1] = str(int(parts[-1]) ^ 1)
    trials = [
        ("wrong CRC", text.replace(original, " ".join(parts)).encode(), readback, "CRC"),
        ("missing frame", text.replace(original, "").encode(), readback, "received frames"),
        ("exit mismatch", raw.replace(b"NATIVE EL0 EXIT PID 1 72", b"NATIVE EL0 EXIT PID 1 71"), readback, "exits"),
        ("lost safety row", raw.replace(b"NATIVE SAFETY DROPPED 0", b"NATIVE SAFETY DROPPED 1"), readback, "journal loss"),
        ("final output active", raw, bytes([1])+bytes(7), "readback"),
    ]
    for name, data, enable, diagnostic in trials:
        try:
            verify(data, enable, hz, clock, policy, case)
        except ValueError as err:
            require(diagnostic in str(err), name + " rejected for unexpected reason: " + str(err))
        else:
            raise ValueError(name + " control accepted")
    witness = verify(raw, readback, hz, clock, policy, case)
    widened = False
    if witness["classification"] == "exact":
        # Widen only the publication's lower endpoint by a single tick. Keep
        # the observed opening operand and both deadlines at their real values.
        original_pub = one((line for line in text.splitlines() if line.startswith("NATIVE SAFETY EVENT 11 ")
                            and line.split()[7] == "16"), "seq4 publication control")
        p = original_pub.split()
        p[5] = str(int(p[5])-1)
        changed = text.replace(original_pub, " ".join(p)).encode()
        require(verify(changed, readback, hz, clock, policy, case)["classification"] == "inconclusive",
                "widening an exact publication admitted false equality")
        widened = True
    return {"interval_cases": 6, "trace_mutations": [t[0] for t in trials],
            "real_exact_widened_to_inconclusive": widened}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--run", type=Path, help="capture with manifest, ELF, full RAM, UART and direct device readback")
    src.add_argument("--uart", type=Path, help="UART-only scoring with separately supplied device readback")
    p.add_argument("--readback", type=Path, help="8 raw bytes at jnox_virtual_permit_enable")
    p.add_argument("--hz", type=int)
    p.add_argument("--clock", choices=("default", "count0"))
    p.add_argument("--policy", choices=("fifo", "rr"))
    p.add_argument("--case", choices=tuple(CALENDARS), help="UART-only frozen calendar (default: arrival-same)")
    p.add_argument("--json", type=Path)
    p.add_argument("--self-test", action="store_true")
    args = p.parse_args()
    try:
        if args.run:
            require(all(v is None for v in (args.hz, args.clock, args.policy, args.readback, args.case)),
                    "sealed-run profile and readback come from its capture")
            result, raw, readback = read_run(args.run)
        else:
            require(all(v is not None for v in (args.hz, args.clock, args.policy, args.readback)),
                    "--uart needs --hz, --clock, --policy and --readback")
            raw, readback = args.uart.read_bytes(), args.readback.read_bytes()
            result = verify(raw, readback, args.hz, args.clock, args.policy, args.case or "arrival-same")
            result.update(input_mode="uart-and-readback", profile_identity="caller-supplied")
        if args.self_test:
            result["checker_controls"] = controls(raw, readback, result["hz"], result["clock"],
                                                  result["policy"], result["profile"])
    except (ValueError, OSError, KeyError, IndexError, struct.error, TypeError) as exc:
        result = {"classification": "invalid", "reason": str(exc)}
    output = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.json:
        args.json.write_text(output, encoding="utf-8")
    print(output, end="")
    return int(result["classification"] == "invalid")


if __name__ == "__main__":
    sys.exit(main())
