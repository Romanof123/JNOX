"""Independent offline analysis. Pass the captures and the original #518 permit lab."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import struct
import zlib


def check(value, reason):
    if not value:
        raise ValueError(reason)


def one(items, reason):
    rows = list(items)
    check(len(rows) == 1, reason)
    return rows[0]


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Elf:
    def __init__(self, data):
        self.data = data
        check(data[:6] == b"\x7fELF\x02\x01" and data[18:20] == b"\xb7\0", "A64 ELF")
        shoff, = struct.unpack_from("<Q", data, 40)
        size, count = struct.unpack_from("<HH", data, 58)
        self.sections = [struct.unpack_from("<II4QII2Q", data, shoff+i*size) for i in range(count)]
        syms = one((s for s in self.sections if s[1] == 2), "ELF symtab")
        strings = self.sections[syms[6]]
        self.names = {}
        for n in range(syms[4], syms[4]+syms[5], syms[9]):
            off, _, _, _, addr, span = struct.unpack_from("<IBBHQQ", data, n)
            if span:
                start = strings[4] + off
                name = data[start:data.index(0, start)].decode()
                self.names[name] = (addr, span)

    def symbol(self, fragment):
        return one((v for k, v in self.names.items() if fragment in k), fragment)

    def code(self, address, size):
        sec = one((s for s in self.sections if s[2]&4 and s[3] <= address and address+size <= s[3]+s[5]), "ELF text")
        start = sec[4]+address-sec[3]
        return self.data[start:start+size]

    def locate(self, fragment, sequence):
        addr, size = self.symbol(fragment)
        func = self.code(addr, size)
        check(func.count(sequence) == 1, fragment+" code identity")
        return addr + func.index(sequence)


PLUGIN = "566bcf18cf261652f4d3b495a73f1172e0f7add1eead37e99bff19c842c69a6c"
KERNEL = {"fifo":"0ad8ba0848b6078fddc59b948aee9563e092455f41f83d8c7a52cc952d3d69f3",
          "rr":"7c4e72a0cdf1e575c2e7956ce46f574a371e7800dc345ec785c0eb8d6612d608"}
PATCH = "1d41e5d87dffd49083e428e217b7aef9a691fbe7e01e19b61d119922979b2e2a"


def clock_ticks(first_ns, last_ns):
    check(last_ns-first_ns == 1, "single-step clock advance")
    return [t*62_500_000//1_000_000_000 for t in (first_ns,last_ns)]


def load_packet(run):
    with gzip.open(run/"protocol.jsonl.gz") as f:
        protocol = [json.loads(line) for line in f]
    return (json.loads((run/"capture.json").read_bytes()), protocol,
            (run/"uart.bin").read_bytes(), (run/"terminal.bin").read_bytes())


def check_run(captures, historical, policy, packet=None, source=None):
    public = historical/"portable"
    original = historical/"out"/"runs"/f"matrix-count0-{policy}-arrival-same"
    replay = captures/(policy+"-01")
    launch = json.loads((original/"launch.json").read_bytes())
    meta,protocol,uart_bytes,device_bytes = load_packet(replay) if packet is None else packet
    frozen = json.loads((public/"source.json").read_bytes())
    if source is not None:
        for name, info in frozen["files"].items():
            check(sha((source/name).read_bytes()) == info["integrated_sha256"], "integrated "+name)
    check(sha((public/"permit-cross-core.patch").read_bytes()) == frozen["patch_sha256"] == launch["source_patch"] == meta["source_patch"] == PATCH, "source patch")
    elf = Elf((original/"kernel.elf").read_bytes())
    check(sha(elf.data) == meta["kernel"] == launch["kernel_sha256"] == KERNEL[policy], "observed image")
    check(meta["observer_so"] == PLUGIN, "observed plugin hash")
    if (captures/"virtual_clock.so").is_file():
        check(sha((captures/"virtual_clock.so").read_bytes()) == PLUGIN, "clock plugin binary")
    check(meta["qemu"] == launch["qemu_sha256"] == "0a63468782d096485932acf6aa0a69d358b3e3a6f68f655e960e9f5e3fc578d8", "QEMU host hash")
    check(meta["policy"] == launch["policy"] == policy and meta["qemu_exit"] == 0, "process")
    for kind,cmd,response in protocol:
        if kind=="rsp":
            check(re.fullmatch(r"(?:vCont;(?:c|s:\d+)|[zZ][12],[\da-f]+,[14]|Hg\d+|qThreadExtraInfo,\d+|p[\da-f]+|m[\da-f]+,[\da-f]+)",cmd), "unexpected RSP command")
        else:
            check(kind=="qmp" and cmd["execute"] in {"qmp_capabilities","query-cpus-fast","qom-get","query-status","cont","stop","pmemsave","quit"} and "error" not in response, "unexpected QMP operation")
    for flag,value in [("-machine","virt-6.2,gic-version=2"),("-cpu","cortex-a72,cntfrq=62500000"),
                       ("-smp","2"),("-accel","tcg,thread=single"),("-icount","shift=0,align=off,sleep=off")]:
        for argv in (meta["argv"],launch["argv"]):
            check(argv.count(flag)==1 and argv[argv.index(flag)+1]==value, "clock and machine settings")
    def qmp(rows, op):
        return [(cmd["arguments"], reply["return"]) for kind,cmd,reply in rows
                if kind == "qmp" and cmd["execute"] == op and "return" in reply]
    index = [i for i,(kind,cmd,_) in enumerate(protocol) if kind == "rsp" and cmd.startswith("vCont;")]
    check(len(index) == 5, "expected 5 stops for these captures")
    inventory = one(qmp(protocol[:index[0]], "query-cpus-fast"), "cpu list")[1]
    affinity = {args["path"]:v for args,v in qmp(protocol[:index[0]], "qom-get") if args["property"] == "mp-affinity"}
    check(sorted((c["cpu-index"],affinity[c["qom-path"]]) for c in inventory) == [(0,0),(1,1)], "real CPU inventory")
    def rsp(rows, cmd):
        return one((a for kind,c,a in rows if kind=="rsp" and c==cmd), cmd)
    def mem(rows, addr, n):
        data = bytes.fromhex(rsp(rows, f"m{addr:x},{n:x}"))
        check(len(data) == n, "short raw read")
        return data
    def w(rows, addr):
        return int.from_bytes(mem(rows,addr,8), "little")
    def reg(rows, num):
        return int.from_bytes(bytes.fromhex(rsp(rows, f"p{num:x}")), "little")
    blocks = [protocol[start:end] for start,end in zip(index,index[1:]+[len(protocol)])]
    def stopped(rows,tid,cpu):
        check("thread:"+tid+";" in rows[0][2] and rsp(rows,"Hg"+tid) == "OK", "selected TID")
        check(bytes.fromhex(rsp(rows,"qThreadExtraInfo,"+tid)).decode().startswith(f"CPU#{cpu} "), "stopped CPU")
        check(reg(rows,33)>>2&3 == 1, "EL1")
        status = one(qmp(rows,"query-status"), "paused status")[1]
        check(status["running"] is False and status["status"]=="debug", "QMP all-stop")
        times = [v for args,v in qmp(rows,"qom-get") if args == {"path":"/","property":"permit-observer-virtual-ns"}]
        check(len(times)==2 and times[0]==times[1], "repeated QEMU time")
        return reg(rows,32),times[0]
    acquire, pre, post, opening, stepped = blocks
    guard_pc,guard_ns = stopped(acquire,"02",1)
    pp,pns = stopped(pre,"02",1)
    pp1,pns1 = stopped(post,"02",1)
    cp,cns = stopped(opening,"01",0)
    cp1,cns1 = stopped(stepped,"01",0)
    watch = elf.symbol("jnox_permit_mapping_event_cpu")[0]+12
    check(acquire[0][2].endswith(f"watch:{watch:016x};") and rsp(protocol[:index[0]],f"Z2,{watch:x},1") == "OK","writer watchpoint")
    for b,command in [(acquire,f"z2,{watch:x},1"),(acquire,f"Z1,{pp:x},4"),(acquire,f"Z1,{cp:x},4"),
                      (pre,f"z1,{pp:x},4"),(opening,f"z1,{cp:x},4")]:
        check(rsp(b,command)=="OK", "ack "+command)
    check([b[0][1] for b in blocks] == ["vCont;c","vCont;c","vCont;s:02","vCont;c","vCont;s:01"], "step selected threads")
    check(pp1==pp+4 and cp1==cp+4 and pns1==pns+1 and cns1==cns+1 and guard_ns<pns<cns, "one instruction")
    path = bytes.fromhex("68e20191090700914a008052ea5a00a9f45601a92a03409214792af8280700916a42029148fd9fc8")
    check(elf.locate("7LoanIpc7publish17",path) + len(path)-4 == pp, "slot stores + indexed cell store + release address/value")
    ctr = bytes.fromhex("37e03bd5e00317aae10314aa")
    check(elf.locate("6safety7service17",ctr)==cp, "MRS X23/CNTPCT then X23 to X0, command X20 to X1")
    check(mem(pre,pp-8,16)==elf.code(pp-8,16) and mem(opening,cp,16)==elf.code(cp,16),"live instructions match original executable")
    branch, = struct.unpack("<I",elf.code(cp+12,4))
    offset = (branch&0x3ffffff) - ((1<<26) if branch&(1<<25) else 0)
    check(branch>>26 == 0x25 and cp+12+offset*4 == elf.symbol("7Session8check_at17")[0], "real branch to check_at")
    channel = elf.symbol("5loans7CHANNEL17")[0]
    page = elf.symbol("jnox_native_loan_pages")[0]
    device = elf.symbol("jnox_virtual_permit_enable")[0]
    taddr = reg(pre,10)
    check((reg(pre,19),reg(pre,23),taddr,reg(pre,25),reg(pre,8)) == (channel,channel,channel+144,3,4), "linked tail base and operands")
    check((w(pre,channel+136),w(pre,taddr),w(post,taddr))==(3,3,4), "head and tail 3 -> 4")
    slot,handle,length = (reg(pre,i) for i in (22,20,21))
    check((slot,handle,length)==(0,16,44) and w(pre,channel+120+8*(3%2))==handle, "handle slot and cell1")
    check(struct.unpack("<4Q",mem(pre,channel,32))==(2,slot,handle,length), "queued descriptor")
    frame = mem(pre,page+4096*slot,length)
    fields = struct.unpack("<BBHHHQQQIB3sI",frame)
    issue = fields[7]
    check(fields==(1,1,44,1,257,1,4,issue,20,1,b"\0"*3,zlib.crc32(frame[:40])), "seq4 request wire")
    uart = uart_bytes.decode("ascii").splitlines()
    def tag(lines, label):
        return [tuple(map(int,l[len(label):].split())) for l in lines if l.startswith(label+" ")]
    for role,tagname in zip(("sender","receiver","supervisor"),("ELF","PEER ELF","PEER2 ELF")):
        app = (historical/"out"/"apps"/(role+".elf")).read_bytes()
        check(elf.data.count(app)==1 and uart.count("NATIVE EL0 "+tagname+" "+sha(app))==1, role+" ELF")
    events = tag(uart,"NATIVE SAFETY EVENT")
    used = w(acquire,elf.symbol("6safety4USED17")[0])
    origin = elf.symbol("6safety3LOG17")[0]
    prefix = b"".join(mem(acquire,origin+off,min(512,used*80-off)) for off in range(0,used*80,512))
    check(list(struct.iter_unpack("<10Q",prefix))==events[:used] and w(acquire,device)==1, "observed serial/RAM prefix, prior enabled")
    commits = [e for e in events if e[0]==5 and e[2:5]==(1,60,2)]
    check([(e[5],e[6],e[7]) for e in commits]==[(0,1,1),(0,1,2),(0,1,3)] and events.index(commits[-1])<used, "exact commits, no later request")
    old = commits[-1][8]
    freq = events[0][2]
    check(freq == 62_500_000, "guest freq")
    D = old+freq*20//1000
    C = reg(stepped,23)
    clo,chi = clock_ticks(cns,cns1)
    check([reg(opening,n) for n in (20,21,25)]==[1,1,60] and clo<=C<=chi,"CHECK PID1 SVC60 and observed clock calibration")
    def get(test):
        return one((e for e in events if test(e)), "matching UART row")
    fault = get(lambda e:e[0]==3)
    check(fault[2:6]==(C,1,3,old) and C>=D and old<issue<C<issue+1_250_000, "prior expiry; successor still fresh")
    decision = get(lambda e:e[0]==12 and e[2:]==(C,1,1,3,old,0,1,1))
    i = events.index(decision)
    head,cmd = events[i+1:i+3]
    check(head[0]==17 and head[2:]==(C,1,3,1,16,44,1,3) and cmd[0]==5 and cmd[2:9]==(1,60,1,0,1,3,old), "opening queue and svc")
    pub = get(lambda e:e[0]==11 and e[4:]==(16,0,1,1,4,issue))
    snapshot = get(lambda e:e[0]==7 and e[2:4]==(16,1))
    check(struct.pack("<6Q",*snapshot[4:])==frame+bytes(4), "receiver protected copy")
    rise,fall=[e for e in events if e[0]==2]
    check(rise[4:6]==(0,1) and fall[4:6]==(1,0) and C<=fall[2]<=fall[3]<=decision[1], "inhibit transition")
    check(events.index(rise)<events.index(pub)<events.index(fault)<events.index(fall)<i<events.index(snapshot), "protected event ordering")
    check(tag(uart,"NATIVE EL0 EXIT PID")==[(0,71),(1,72),(2,73)] and tag(uart,"NATIVE SAFETY DROPPED")==[(0,)], "completion")
    check(tag(uart,"NATIVE CROSS LOAN RECORDS")==[(18,0)] and tag(uart,"NATIVE FIXED DROPPED")==[(188,)], "trace extents")
    check(tag(uart,"NATIVE LOAN STATE")==[(4,4,0,1,0,0,16,0)] and tag(uart,"NATIVE LOAN PAGE")==[(i,0,0,0) for i in range(3)],"terminal loan state")
    dump,_=one(qmp(protocol,"pmemsave"),"device dump")
    check(dump["val"]==device and dump["size"]==8 and dump["filename"].endswith("/"+replay.name+"/terminal.bin") and device_bytes==bytes(8), "terminal output")
    loan_rows = [tuple(map(int,l.split()[3:])) for l in uart if re.match(r"NATIVE CROSS LOAN \d",l)]
    ordinary = [row[1:6] for row in loan_rows if row[4] == handle]
    check(ordinary==[(1,0,33,16,0),(1,0,34,16,44),(0,1,35,16,44),(0,1,36,16,0)], "ordinary grant publish receive release")
    plo,phi = clock_ticks(pns,pns1)
    check(pub[2]<=plo<=phi<=pub[3], "store inside guest window")
    base_rows = tag((original/"uart.bin").read_text().splitlines(), "NATIVE SAFETY EVENT")
    base_c = one((e[2] for e in base_rows if e[0]==3),"original C")
    base_ba = one((e[2:4] for e in base_rows if e[0]==11 and e[4:9]==(16,0,1,1,4)),"original B/A")
    return dict(policy=policy,P_PC=hex(pp),C_PC=hex(cp),P_ns=[pns,pns1],C_ns=[cns,cns1],P_ticks=[plo,phi],C=C,D=D,seq3_issue=old,
                seq4_issue=issue,crc32=f"{fields[-1]:08x}",wire=frame.hex(),tail_addr=hex(taddr),head=list(head[5:8]),seq4_request=fields[9],
                B_A=pub[2:4],fall=fall[2:4],eq=(plo==phi==C==D),C_displacement=C-base_c,original_B_A=base_ba,original_C=base_c,
                p_minus_original_A=plo-base_ba[1],observed_safety_rows=len(events),guard_pc=hex(guard_pc))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("lab", type=Path)
    p.add_argument("historical", type=Path)
    p.add_argument("--source", type=Path, help="optional checkout of the frozen #518 permit workload")
    a=p.parse_args()
    print(json.dumps([check_run(a.lab,a.historical,policy,source=a.source) for policy in ("fifo","rr")],indent=2))
