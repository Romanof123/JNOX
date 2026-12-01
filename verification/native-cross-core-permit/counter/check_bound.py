#!/usr/bin/env python3
"""Replay the successful seq4 publication path from six frozen QEMU 6.2 counted captures."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

KERNELS = {
    "fifo-before": "e21250291e292e1670404f0875dd82645f1e357d24735a8ce0e71ef2b325afd2",
    "fifo-same": "0ad8ba0848b6078fddc59b948aee9563e092455f41f83d8c7a52cc952d3d69f3",
    "fifo-after": "ab6b36095ba52fd3d35077ed38f79b3bc200abdb4fc090cf953eda3c4e26ffa2",
    "rr-before": "61dafb05a7dc7ae619ae800d4c3978470b6584bb0ba84a575363fc7181dbe9a5",
    "rr-same": "7c4e72a0cdf1e575c2e7956ce46f574a371e7800dc345ec785c0eb8d6612d608",
    "rr-after": "706a2c03f137fb4b59c5ec08884cfcaf94e19cf1313bb8753015423f1ad9dc0d",
}
QEMU = "0a63468782d096485932acf6aa0a69d358b3e3a6f68f655e960e9f5e3fc578d8"
PATCH = "1d41e5d87dffd49083e428e217b7aef9a691fbe7e01e19b61d119922979b2e2a"


def need(condition, message):
    if not condition:
        raise ValueError(message)


def only(items):
    values = list(items)
    need(len(values) == 1, f"expected one match, found {len(values)}")
    return values[0]


def code(elf, objdump):
    dis = subprocess.check_output([objdump, "-dC", "--no-show-raw-insn", str(elf)], text=True)
    funcs, inst = [], {}
    for line in dis.splitlines():
        label = re.match(r"^([\da-f]+) <(.+)>:$", line)
        if label:
            funcs.append((int(label[1], 16), label[2]))
        op = re.match(r"^\s*([\da-f]+):\s+(\S+)\s*(.*)$", line)
        if op:
            inst[int(op[1], 16)] = (op[2], op[3].split("//")[0].strip())

    def start(name):
        return only(a for a, label in funcs if name in label)

    def check(pc, mnemonic, operands):
        need(pc in inst and inst[pc][0] == mnemonic and re.fullmatch(operands, inst[pc][1]),
             f"instruction mismatch at {pc:#x}: {inst.get(pc)}")

    def call(pc, target):
        check(pc, "bl", f"{target:x} <.+>")

    svc, pub, apply = map(start, ("13service_other17", "::LoanIpc::publish", "::loans::apply"))
    tail, fill = map(start, ("::loan::loan_publish", "memset"))
    B, A, P = svc+0x124, svc+0x14c, pub+0x11c
    check(B, "mrs", "x26, cntpct_el0")
    call(svc+0x13c, pub)
    check(A, "mrs", "x8, cntpct_el0")
    call(pub+0xe4, apply)
    call(apply+0x98, tail)
    check(P-4, "add", "x10, x19, #0x90")
    check(P, "stlr", r"x8, \[x10\]")
    check(tail+0x20, "mov", "x19, x2")
    check(tail+0x24, "mov", "x20, x1")
    check(tail+0x40, "adr", r"x8, [0-9a-f]+ <jnox_native_loan_pages>")
    backing = int(inst[tail+0x40][1].split()[1],16)
    check(tail+0x44, "add", "x8, x8, x20, lsl #12")
    check(tail+0x48, "mov", "w9, #0x1000")
    check(tail+0x4c, "sub", "x2, x9, x19")
    check(tail+0x50, "add", "x0, x8, x19")
    check(tail+0x54, "mov", "w1, wzr")
    call(tail+0x58, fill)
    check(tail+0x60, "dsb", "ishst")
    # (-dest)&7 determines leading padding; x10 is the post-alignment count.
    for off, mnemonic, args in [(0x08,"neg","x11, x0"), (0x0c,"and","x8, x11, #0x7"),
                               (0x10,"add","x9, x0, x8"), (0x78,"sub","x10, x2, x8"),
                               (0x7c,"and","x8, x10, #0xfffffffffffffff8"),
                               (0x80,"add","x8, x9, x8"), (0x9c,"str",r"x11, \[x9\], #8"),
                               (0xa0,"cmp","x9, x8"), (0xa4,"b.cc",f"{fill+0x9c:x} <.+>")]:
        check(fill+off,mnemonic,args)
    # After A, 15 straight-line instructions reach the call logging event 11.
    expected = "cmp csel csel csel sxtw tst csel stp stp mov stp stp add mov bl".split()
    need([inst[A+4*i][0] for i in range(1,16)] == expected, "post-A logging path")
    logger = start("6safety3log17")
    check(A+56,"mov","w0, #0xb")
    call(A+60,logger)
    check(logger,"str",r"x30, \[sp, #-48\]!")
    # The two monomorphized transaction bodies check the same linked SERVING
    # symbol and release it after the operation. Extract both call sites.
    check_fn = start("::safety::service")
    C = check_fn+0x7c
    check(C,"mrs","x23, cntpct_el0")
    call(C+12, start("::Session::check_at"))
    lock_slots = {}
    for target in (start("::loans::service_locked"), check_fn):
        matches = []
        for i, (a, name) in enumerate(funcs[:-1]):
            if not name.endswith("::loan_transaction::with"):
                continue
            end = funcs[i+1][0]
            for pc in range(a,end,4):
                if inst[pc][0] == "bl" and inst[pc][1].startswith(f"{target:x} "):
                    serving = only(op.split(", ")[1].split()[0] for addr,(mn,op) in inst.items()
                                   if a <= addr < pc and mn=="adr" and "7SERVING" in op)
                    check(pc+12,"stlr",r"x8, \[x20\]")
                    matches.append((serving, pc, pc+12))
        lock_slots[target] = only(matches)
    need(len({value[0] for value in lock_slots.values()}) == 1, "shared transaction")
    return dict(B=hex(B), A=hex(A), P=hex(P), C=hex(C), loop=hex(fill+0x9c), backing=hex(backing),
                logging_call=hex(A+60), lock_call_and_release=[[hex(v[1]),hex(v[2])] for v in lock_slots.values()])


def scan(run, key, objdump):
    launch = json.loads((run/"launch.json").read_bytes())
    receipts = json.loads((run/"result.json").read_bytes())
    argv = launch["argv"]
    for flag, value in (("-icount","shift=0,align=off,sleep=off"),("-accel","tcg,thread=single"),
                        ("-smp","2"),("-cpu","cortex-a72,cntfrq=62500000"),("-machine","virt-6.2,gic-version=2")):
        need(argv.count(flag) == 1 and argv[argv.index(flag)+1] == value, flag)
    need(launch["qemu_sha256"] == QEMU and launch["source_patch"] == PATCH, "build provenance")
    for fn in ("kernel.elf","uart.bin","jnox_permit_safety_event_cpu.bin"):
        h = hashlib.sha256((run/fn).read_bytes()).hexdigest()
        need(h==receipts["hashes"][fn], fn)
        if fn=="kernel.elf":
            need(h==KERNELS[key]==launch["kernel_sha256"], "frozen kernel")
    pcs = code(run/"kernel.elf", objdump)
    lines = (run/"uart.bin").read_text().splitlines()
    def rows(prefix):
        return [(i+1,list(map(int, l[len(prefix):].split()))) for i,l in enumerate(lines) if l.startswith(prefix)]
    events=rows("NATIVE SAFETY EVENT ")
    core=(run/"jnox_permit_safety_event_cpu.bin").read_bytes()
    need(only(r[2] for _,r in events if r[0]==1)==62500000, "guest timer")
    pub=only(e for e in events if e[1][0]==11 and e[1][4:9]==[16,0,1,1,4])
    fault=only(e for e in events if e[1][0]==3 and e[1][3:5]==[1,3])
    B,A=pub[1][2:4]
    C,issue=fault[1][2],fault[1][5]
    D=issue+1_250_000
    check=only(e for e in events if e[1][0]==12 and e[1][2:10]==[C,1,1,3,issue,0,1,1])
    need(core[events.index(pub)]==1 and core[events.index(check)]==0,"observed core")
    transfer=only((i,list(map(int,l.split()[3:]))) for i,l in enumerate(lines,1)
                  if re.match(r"^NATIVE CROSS LOAN \d+ 1 0 34 16 44 ",l))
    ix=transfer[1][6]
    map_line, leaf=rows("NATIVE LOAN MAP ")[ix]
    need(transfer[1][7]==ix+1 and leaf[:4]==[2,0,0,44] and leaf[4] and not any(leaf[5:]), "seq4 writer revoke")
    pa=leaf[4] & 0x0000fffffffff000
    need(pa==int(pcs["backing"],16) and leaf[4]&0xfff==0xf43, "linked slot zero writer page")
    head=only(r for _,r in events if r[0]==17 and r[2]==C)
    need(head[5:8]==([1,16,44] if pub[0]<check[0] else [0,0,0]), "opening head")
    pointer=pa+44
    pad=(-pointer)%8
    trips=(4096-44-pad)//8
    ticks=(3*trips)//16
    need(pad==4 and trips==506 and A-B>=ticks, "tail bound or captured bracket")
    need((pub[0]<check[0] and C-A>=1) or (check[0]<pub[0] and C<=B), "transaction order or clock")
    return dict(kernel=KERNELS[key], pc=pcs, read_B_A_C_D=[B,A,C,D], observed_width=A-B,
                ticks_relative_to_D=[B-D,A-D,C-D], head=head[5:8], page_pa=hex(pa), narrow_store_loop_trips=trips,
                minimum_B_to_P_counted_ns=trips*3,minimum_B_to_A_ticks=ticks,
                uart_lines=dict(publication=pub[0],opening_check=check[0],revoke=map_line,transfer=transfer[0]))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--runs",required=True,type=Path)
    p.add_argument("--objdump",default="aarch64-linux-gnu-objdump")
    p.add_argument("--out",type=Path)
    args=p.parse_args()
    results={}
    for key in KERNELS:
        policy, case=key.split("-")
        results[key]=scan(args.runs/f"matrix-count0-{policy}-arrival-{case}",key,args.objdump)
    rendered=json.dumps(results,indent=2)+"\n"
    if args.out: args.out.write_text(rendered)
    else: print(rendered,end="")
