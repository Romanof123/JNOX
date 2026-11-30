"""Independently parse a #516 boot and corroborate ELF, command and raw bytes."""
import hashlib
import argparse
import json
from pathlib import Path
import re
import struct
import sys

PROFILES = ("count0-single", "default-multi")
N = 64
HZ = 62500000
WORDS = re.compile(r"(?:0|[1-9][0-9]*)\Z")

def check(ok, why):
    if not ok:
        raise ValueError(why)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read_json(path):
    return json.loads(path.read_bytes())

def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")

def parse_argv(profile, receipt):
    check(profile in PROFILES and receipt["profile"] == profile, "profile label")
    argv = receipt["argv"]
    check(Path(argv[0]).name == "qemu-system-aarch64", "emulator name")
    expected = {
        "-machine":"virt-6.2,gic-version=2,secure=off,virtualization=off",
        "-cpu":"cortex-a72,cntfrq=62500000","-smp":"2","-m":"128M",
        "-accel":"tcg,thread=" + ("single" if profile == PROFILES[0] else "multi"),
        "-display":"none","-monitor":"none","-serial":"stdio","-kernel":None,
    }
    if profile == PROFILES[0]:
        expected["-icount"] = "shift=0,align=off,sleep=off"
    flags = {"-nodefaults", "-no-reboot"}
    j = 1
    while j < len(argv):
        arg = argv[j]
        if arg in flags:
            flags.remove(arg)
            j += 1
            continue
        check(arg in expected and j + 1 < len(argv), "unexpected launch option " + arg)
        val = expected.pop(arg)
        check((val is None and Path(argv[j+1]).name == "probe.elf") or val == argv[j+1], "launch option " + arg)
        j += 2
    check(not (expected or flags), "missing launch options")

def symbols_from_elf(path):
    data = path.read_bytes()
    check(data[:7] == b"\x7fELF\x02\x01\x01" and struct.unpack_from("<H",data,18)[0] == 183,"architecture")
    shoff, = struct.unpack_from("<Q",data,40)
    shsize,shnum = struct.unpack_from("<HH",data,58)
    def section(i):
        return struct.unpack_from("<IIQQQQIIQQ",data,shoff+shsize*i)
    symbols = {}
    for i in range(shnum):
        _, kind, _, _, off, size, strtab, _, _, step = section(i)
        if kind != 2:
            continue
        start = section(strtab)[4]
        for p in range(off,off+size,step):
            name,_,_,_,addr,_ = struct.unpack_from("<IBBHQQ",data,p)
            desc = data[start+name:data.index(0,start+name)].decode("ascii")
            if desc:
                symbols[desc] = addr
    return symbols

def get(text, prefix, n):
    row = text.split(" ")
    check(row[:len(prefix)] == prefix and len(row) == n + len(prefix), "field shape " + str(prefix))
    items = row[len(prefix):]
    check(all(WORDS.fullmatch(w) and int(w) < 1 << 64 for w in items), "numeric field")
    return list(map(int,items))

def parse_uart(raw, stacks):
    check(raw.endswith(b"\n"),"partial UART")
    lines = raw.decode("ascii").splitlines()
    check(len(lines)==N+5, "record count")
    check(lines[1]=="PSCI_HVC_CPU_ON 0" and lines[3]=="CONTEXT " + str(0x504349), "PSCI result or context")
    check(lines[-1] == f"DONE {N}", "footer")
    cpus = []
    for idx,line in enumerate((lines[0],lines[2])):
        mpidr,hz,el,sp,active,sctlr = get(line,["CPU",str(idx)],6)
        check((mpidr & 0xff00ffffff)==idx and hz==HZ and el==1, "CPU frequency, EL or affinity")
        check(sp==stacks[idx][1] and sp % 16 == 0,"CPU SP")
        check(stacks[idx][0] <= active <= sp and active % 16 == 0,"active stack")
        check(sctlr & 5 == 0,"MMU or data cache enabled")
        cpus.append(dict(mpidr=mpidr,hz=hz,el=el,sp=sp,active_sp=active,sctlr_el1=sctlr))
    groups = {name:[] for name in ("A_B","B_C","C_D","D_nextA","A_C","B_D","A_nextA","B_nextB","C_nextC","D_nextD")}
    violations = []
    last = None
    examples = []
    all_equal = []
    for g,line in enumerate(lines[4:-1],1):
        a,b,c,d = row = get(line,["S",str(g)],4)
        if a == b == c == d:
            all_equal.append(g)
        pairs = [("A_B",a,b),("B_C",b,c),("C_D",c,d),("A_C",a,c),("B_D",b,d)]
        if last is not None:
            pairs.append(("D_nextA",last[3],a))
            pairs += [(f"{key}_next{key}",x,y) for key,x,y in zip("ABCD",last,row)]
        for name,x,y in pairs:
            groups[name].append(y-x)
            if y < x:
                violations.append(dict(generation=g,pair=name,prior=x,following=y,delta=y-x))
        if len(examples) < 3:
            examples.append(row)
        last = row
    stats = {k:dict(min=min(v),max=max(v),comparisons=len(v),ties=v.count(0),backward=sum(x<0 for x in v)) for k,v in groups.items()}
    edges = ["A_B","B_C","C_D","D_nextA"]
    return dict(cpus=cpus,stats=stats,violations=violations,samples=N,first_three_rows=examples,
                all_four_equal_generations=all_equal,
                causal_comparisons=sum(len(groups[k]) for k in edges),
                causal_reversals=sum(stats[k]["backward"] for k in edges),
                causal_ties=sum(stats[k]["ties"] for k in edges))

def inspect_image(path):
    data = path.read_bytes()
    phoff, = struct.unpack_from("<Q",data,32)
    phsize, phnum = struct.unpack_from("<HH",data,54)
    loads = []
    counters = []
    hvc = []
    for i in range(phnum):
        kind,flags,off,va,pa,filesz,memsz,align = struct.unpack_from("<II6Q",data,phoff+i*phsize)
        if kind != 1:
            continue
        segment = data[off:off+filesz]
        loads.append(dict(va=va,pa=pa,flags=flags,filesz=filesz,memsz=memsz,align=align,sha256=hashlib.sha256(segment).hexdigest()))
        if not flags & 1:
            continue
        code = [w for (w,) in struct.iter_unpack("<I",segment[:len(segment)//4*4])]
        for j,w in enumerate(code):
            if w == 0xd4000002:
                hvc.append(hex(va+4*j))
            if w & 0xffffffe0 != 0xd53be020:
                continue
            check(code[j-2:j] == [0xd5033f9f,0xd5033fdf] and code[j+1] == 0xd5033fdf,"DSB SY and both ISBs around CNTPCT")
            check(code[j+3] & 0xfffffc00 == 0xc89ffc00 and code[j+4:j+6] == [0xd5033f9f,0xd503209f],"STLR, DSB SY, SEV publication")
            counters.append(hex(va+4*j))
    check(len(counters) == 4 and len(hvc) == 2 and len(loads) == 2,"sampling or PSCI site count")
    return dict(elf_sha256=sha(path),segments=loads,cntpct_pc=counters,hvc_pc=hvc)

def analyze(source, build, run, profile, qemu=None):
    meta = read_json(run/"run.json")
    parse_argv(profile, meta)
    check(meta.get("timed_out") is False and meta["returncode"] == 0, "QEMU exit")
    check("version 6.2." in meta["qemu_version"],"QEMU version")
    check(meta["argv"][0] == meta["qemu"] and re.fullmatch("[a-f0-9]{64}",meta["qemu_sha256"]), "emulator receipt")
    if qemu:
        check(sha(qemu) == meta["qemu_sha256"],"QEMU binary")
    receipt = read_json(build/"build.json")
    check(sha(build/"probe.elf") == meta["elf_sha256"] == receipt["elf_sha256"] and meta["argv"][meta["argv"].index("-kernel")+1] == meta["elf"],"ELF receipt")
    check(sha(run/"uart.bin") == meta["uart_sha256"] and sha(run/"qemu.stderr") == meta["stderr_sha256"],"capture digest")
    check(meta["sources"] == receipt["sources"] == {p:sha(source/p) for p in ("start.S","probe.c","probe.ld","run.py")},"source digests")
    syms = symbols_from_elf(build/"probe.elf")
    st = [[syms[f"__stack{cpu}_bottom"],syms[f"__stack{cpu}_top"]] for cpu in (0,1)]
    check(st == meta["stacks"] and st[0][1] <= st[1][0] and syms["__bss_end"] <= st[0][0],"disjoint stacks")
    check(all(hi-lo == 4096 and lo % 4096 == 0 for lo,hi in st),"stack extent")
    check(syms["_start"] == 0x40200000 and all(syms[k] % 8 == 0 for k in ("request","ack","returned","done")),"entry or synchronization words")
    report = parse_uart((run/"uart.bin").read_bytes(),st)
    report.update(profile=profile, uart_sha256=meta["uart_sha256"], image=inspect_image(build/"probe.elf"))
    return report

def controls(run,profile):
    meta = read_json(run/"run.json")
    ln = (run/"uart.bin").read_text("ascii").splitlines()
    st = meta["stacks"]
    def parse(lines):
        return parse_uart(("\n".join(lines)+"\n").encode("ascii"),st)
    def rejected(fn):
        try:
            fn()
        except (ValueError,KeyError) as exc:
            return str(exc)
        raise ValueError("negative control unexpectedly accepted")
    result = {}
    for label,no,pos,value in (("wrong-affinity",2,2,0),("wrong-frequency",0,3,62500001),("aliased-stack",2,5,st[0][1]),("wrong-generation",4,1,2)):
        lines = ln.copy()
        words = lines[no].split()
        words[pos] = str(value)
        lines[no] = " ".join(words)
        result[label] = rejected(lambda: parse(lines))
    result["missing-row"] = rejected(lambda:parse(ln[:7]+ln[8:]))
    result["wrong-profile"] = rejected(lambda:parse_argv(PROFILES[1-PROFILES.index(profile)],dict(meta, profile=PROFILES[1-PROFILES.index(profile)])))
    # Synthetic monotonic, tied and reversed controls. Preserve all real CPU metadata.
    synthetic = ln[:4] + [f"S {g} {10*g} {10*g+1} {10*g+2} {10*g+3}" for g in range(1,N+1)] + ln[-1:]
    check(parse(synthetic)["causal_reversals"] == 0, "strict control")
    synthetic[4] = "S 1 10 10 12 13"
    check(parse(synthetic)["causal_ties"] == 1, "tie detection")
    synthetic[4] = "S 1 10 9 12 13"
    s = parse(synthetic)
    check(s["causal_reversals"] == 1 and s["violations"][0]["pair"] == "A_B","reversal detection")
    result["synthetic_compare"] = ["strict","one tie","one A_B reversal"]
    return result

if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,help="portable evidence directory containing both cohort directories")
    p.add_argument("--cohort",choices=("development","independent"),help="evidence directory name under --root")
    p.add_argument("--source",type=Path,help="directory containing the four captured source files")
    p.add_argument("--build",type=Path,help="directory with probe.elf and build.json")
    p.add_argument("--capture",type=Path,help="capture directory for one selected --profile")
    p.add_argument("--profile",choices=PROFILES)
    p.add_argument("--qemu",type=Path,help="optionally check a local emulator's bytes against the receipt")
    p.add_argument("--out",type=Path,help="optional directory to receive detailed reports")
    args=p.parse_args()
    if (args.capture and not args.profile) or bool(args.cohort) != bool(args.root):
        p.error("--capture requires --profile; specify --root and --cohort together")
    root = args.root/args.cohort if args.root else here
    packet = args.root or here
    source = args.source or next((d for d in (packet/"source",packet,packet.parent) if (d/"probe.c").is_file()),None)
    if not source:
        p.error("use --source to identify the captured four source files")
    build = args.build or root/"build"
    out = args.out or (None if args.root else here)
    if out:
        out.mkdir(parents=True, exist_ok=True)
    failed_order = False
    for profile in ((args.profile,) if args.profile else PROFILES):
        run = args.capture or root/profile
        report = analyze(source, build, run, profile, args.qemu)
        negative = controls(run,profile)
        if out:
            write_json(out/(profile+"-independent.json"),report)
            write_json(out/(profile+"-controls.json"),negative)
        failed_order |= bool(report["causal_reversals"] or report["stats"]["A_C"]["max"] <= 0 or report["stats"]["B_D"]["max"] <= 0)
        print(profile,report["causal_comparisons"],report["causal_ties"],report["causal_reversals"],report["stats"]["A_C"],report["stats"]["B_D"])
    sys.exit(int(failed_order))
