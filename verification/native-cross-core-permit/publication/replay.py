"""Score debugger protocol, UART and the physical output word offline."""
import argparse
import gzip
import json
from pathlib import Path
import re
import struct
import zlib

ELFS = {"fifo":"0ad8ba0848b6078fddc59b948aee9563e092455f41f83d8c7a52cc952d3d69f3",
        "rr":"7c4e72a0cdf1e575c2e7956ce46f574a371e7800dc345ec785c0eb8d6612d608"}
QEMU = "0a63468782d096485932acf6aa0a69d358b3e3a6f68f655e960e9f5e3fc578d8"
PATCH = "1d41e5d87dffd49083e428e217b7aef9a691fbe7e01e19b61d119922979b2e2a"
PLUGIN = "566bcf18cf261652f4d3b495a73f1172e0f7add1eead37e99bff19c842c69a6c"
ROLES = {b"ELF": b"1fbce5cfff3859439364cedfcc0a155a7506d645a5916e9fadde28690701b6b9",
         b"PEER ELF": b"23dc32f746d2488a05e94ae6cd796ea74b091919a1db62345cfbfd6b7b7dba67",
         b"PEER2 ELF": b"70ef2665a23fda25b4c66110e153012910bb560cb04344f812db4b2502e2102c"}
CHANNEL, PAGE, WATCH, DEVICE, USED, JOURNAL = (0x4022eac0, 0x4026f000, 0x4022ed1c,
                                                0x40264f70, 0x40264f38, 0x4023cf38)

def need(value, message):
    if not value:
        raise ValueError(message)

def only(rows, label):
    values = list(rows)
    need(len(values)==1, f"expected one {label}, got {len(values)}")
    return values[0]

def load(run):
    with gzip.open(run/"protocol.jsonl.gz","rt") as stream:
        protocol=[json.loads(line) for line in stream]
    return (json.loads((run/"capture.json").read_bytes()), protocol,
            (run/"uart.bin").read_bytes(), (run/"terminal.bin").read_bytes())

def little(value):
    return int.from_bytes(bytes.fromhex(value),"little")

def reply(rows, command):
    return only((answer for kind, cmd, answer in rows if kind=="rsp" and cmd==command),command)

def memory(rows,address,n):
    result=bytearray()
    for offset in range(0,n,512):
        size=min(512,n-offset)
        value=bytes.fromhex(reply(rows,f"m{address+offset:x},{size:x}"))
        need(len(value)==size,"RSP read length")
        result.extend(value)
    return bytes(result)

def word(rows,address):
    return int.from_bytes(memory(rows,address,8),"little")

def qmp(rows, op, args=None):
    return [resp["return"] for kind,cmd,resp in rows if kind=="qmp" and cmd["execute"]==op
            and (args is None or cmd["arguments"]==args) and "return" in resp]

def decoded_stop(rows):
    _,command,description=rows[0]
    matched=re.fullmatch(r"T05thread:([0-9a-f]+);(?:watch:([0-9a-f]+);)?",description)
    need(matched is not None, "debugger stop")
    tid=matched[1]
    need(reply(rows,"Hg"+tid)=="OK","selected stopped CPU")
    cpu=bytes.fromhex(reply(rows,"qThreadExtraInfo,"+tid)).decode("ascii")
    ident=re.match(r"CPU#(\d+)\b",cpu)
    need(ident is not None and little(reply(rows,"p21"))>>2&3==1,"CPU identity and EL1")
    status=only(qmp(rows,"query-status"),"VM status")
    need(not status["running"] and status["status"]=="debug","QEMU all-stop")
    samples=qmp(rows,"qom-get",{"path":"/","property":"permit-observer-virtual-ns"})
    need(len(samples)==2 and samples[0]==samples[1] and type(samples[0])==int,
         "repeat stable stopped virtual clock")
    return {"command":command, "tid":tid, "cpu":int(ident[1]), "pc":little(reply(rows,"p20")),
            "ns":samples[0], "watch":int(matched[2],16) if matched[2] else None, "raw":rows}

def tick_interval(start,end):
    need(end==start+1, "one instruction must cost exactly one observed virtual ns")
    return [start//16,end//16]

def check_debug_points(protocol, starts, stops, P, C):
    # A reported stop must follow a successful insertion at that exact site.
    active=set()
    registered={(2,WATCH,1),(1,P,4),(1,C,4)}
    boundaries=dict(zip(starts,stops))
    for i,(kind,cmd,answer) in enumerate(protocol):
        if kind!="rsp":
            continue
        if cmd[0] in "Zz":
            typ,address,length=cmd[1:].split(",")
            point=(int(typ),int(address,16),int(length,16))
            need(point in registered and answer=="OK","debug point address/acknowledgement")
            if cmd[0]=="Z":
                need(point not in active,"duplicate debug point")
                active.add(point)
            else:
                need(point in active,"removing unregistered debug point")
                active.remove(point)
        elif i in boundaries:
            stop=boundaries[i]
            if cmd=="vCont;c":
                site=(2,stop["watch"],1) if stop["watch"] is not None else (1,stop["pc"],4)
                need(site in active,"matching armed debug point at continue stop")
            else:
                need(stop["watch"] is None,"single-step trap reason")
    need(not active,"all debug points removed")

def score(meta,protocol,uart,device):
    policy=meta["policy"]
    need(meta["kernel"]==ELFS[policy] and meta["qemu"]==QEMU and meta["source_patch"]==PATCH and
         meta["qemu_exit"]==0 and "error" not in meta,"pinned completed observer")
    need(meta.get("observer_so")==PLUGIN and meta["argv"].count("-plugin")==1,
         "hash-checked QEMU clock observer")
    argv=meta["argv"]
    expected={"-machine":"virt-6.2,gic-version=2","-cpu":"cortex-a72,cntfrq=62500000",
              "-smp":"2","-m":"128M","-accel":"tcg,thread=single","-icount":"shift=0,align=off,sleep=off"}
    for k,v in expected.items():
        need(argv.count(k)==1 and argv[argv.index(k)+1]==v,"frozen profile "+k)
    P,C,check_at=(0x402061b8,0x40205174,0x40204ec0)
    if policy=="rr":
        P,C,check_at=P+4,C+4,check_at+4
    starts=[]
    for i,(kind,cmd,resp) in enumerate(protocol):
        if kind=="rsp":
            need(re.fullmatch(r"(?:[zZ][12],[0-9a-f]+,[14]|vCont;(?:c|s:[0-9a-f]+)|Hg[0-9a-f]+|qThreadExtraInfo,[0-9a-f]+|p[0-9a-f]+|m[0-9a-f]+,[0-9a-f]+)",cmd),
                 "unexpected debugger operation")
            if cmd.startswith("vCont;"):
                starts.append(i)
        else:
            need(kind=="qmp" and cmd["execute"] in {"qmp_capabilities","query-cpus-fast","qom-get",
                 "query-status","cont","stop","pmemsave","quit"}, "unexpected QMP command")
    need(starts and len(starts)%2==1,"guard and paired stops")
    sections=[protocol[a:b] for a,b in zip(starts,starts[1:]+[len(protocol)])]
    stops=[decoded_stop(section) for section in sections]
    check_debug_points(protocol, starts, stops, P, C)
    inventory=only(qmp(protocol,"query-cpus-fast"),"inventory")
    identities=sorted((c["cpu-index"],qmp(protocol,"qom-get",{"path":c["qom-path"],"property":"mp-affinity"}))
                      for c in inventory)
    need(identities==[(0,[0]),(1,[1])],"CPU index/affinity")
    marker=stops[0]
    need(marker["cpu"]==1 and marker["watch"]==WATCH and word(marker["raw"],DEVICE)==1,
         "seq4 acquire, prior output enabled")
    used=word(marker["raw"],USED)
    need(0<used<=2048,"event storage bounds")
    journal=memory(marker["raw"],JOURNAL,used*80)
    commits=[e for e in struct.iter_unpack("<10Q",journal) if e[0]==5 and e[2:6]==(1,60,2,0)]
    need([e[6:8] for e in commits]==[(1,1),(1,2),(1,3)],"accepted seq1..3")
    old=commits[-1][8]
    D=old+1_250_000
    def tag(prefix):
        return [tuple(map(int,line[len(prefix):].split())) for line in uart.splitlines()
                if line.startswith(prefix) and line[len(prefix):len(prefix)+1].isdigit()]
    for role,sha256 in ROLES.items():
        prefix=b"NATIVE EL0 "+role+b" "
        need([l[len(prefix):] for l in uart.splitlines() if l.startswith(prefix)]==[sha256],
             "pinned role ELF "+role.decode("ascii"))
    events=tag(b"NATIVE SAFETY EVENT ")
    need(list(struct.iter_unpack("<10Q",journal))==events[:used],"acquisition journal and final UART")
    need(only((e for e in events if e[0]==1),"boot")[2]==62_500_000,"guest clock frequency")
    pub=only((e for e in events if e[0]==11 and e[4:9]==(16,0,1,1,4)),"seq4 publication")
    fault=only((e for e in events if e[0]==3),"fault")
    c=fault[2]
    need(fault[3:6]==(1,3,old) and c>=D,"accepted predecessor and expiry")
    decision=only((e for e in events if e[0]==12 and e[2:]==(c,1,1,3,old,0,1,1)),"opening decision")
    pos=events.index(decision)
    need(pos+2<len(events),"opening decision completeness")
    head,returned=events[pos+1:pos+3]
    need(head[0]==17 and head[2:5]==(c,1,3) and head[8:]==(1,3),"opening queue")
    need(returned[0]==5 and returned[2:]==(1,60,1,0,1,3,old,2),"opening CHECK syscall return")
    edges=[e for e in events if e[0]==2]
    need(len(edges)==2,"one output rise and one fall")
    rise,fall=edges
    need(rise[4:6]==(0,1) and fall[4:6]==(1,0) and
         events.index(rise)<events.index(fault)<events.index(fall)<events.index(decision) and
         c<=fall[2]<=fall[3]<=decision[1],"in-CHECK high-to-low device edge")
    need([r for r in events if r[0]==5 and r[2:6]==(1,60,2,0)]==commits,"no later commit")
    loans=tag(b"NATIVE CROSS LOAN ")
    need(tag(b"NATIVE CROSS LOAN RECORDS ")==[(len(loans),0)] and
         tag(b"NATIVE SAFETY DROPPED ")==[(0,)] and tag(b"NATIVE EL0 EXIT PID ")==[(0,71),(1,72),(2,73)]
         and device==bytes(8) and tag(b"NATIVE LOAN STATE ")==[(4,4,0,1,0,0,16,0)],"terminal controls")
    need(tag(b"NATIVE LOAN PAGE ")==[(i,0,0,0) for i in range(3)],"all loan pages free at teardown")
    dump=only((cmd["arguments"] for kind,cmd,resp in protocol if kind=="qmp" and
               cmd["execute"]=="pmemsave" and "return" in resp),"output word")
    need(dump["val"]==DEVICE and dump["size"]==8 and dump["filename"].endswith("/terminal.bin"),"linked output word")
    publications,checks=[],[]
    for before,after in zip(stops[1::2],stops[2::2]):
        pc=before["pc"]
        source,target=before["raw"],after["raw"]
        need(before["command"]=="vCont;c" and after["command"]=="vCont;s:"+before["tid"] and
             after["tid"]==before["tid"] and after["cpu"]==before["cpu"] and after["pc"]==pc+4 and
             reply(source,f"z1,{pc:x},4")=="OK","step selected instruction and core")
        interval=tick_interval(before["ns"],after["ns"])
        if pc==P:
            need(before["cpu"]==1 and memory(source,P-8,16).hex()=="280700916a42029148fd9fc8684e40f9",
                 "CPU1 linked STLR x8,[x10]")
            expected_regs={8:4,10:CHANNEL+0x90,19:CHANNEL,20:16,21:44,22:0,23:CHANNEL,25:3}
            need(all(little(reply(source,f"p{n:x}"))==v for n,v in expected_regs.items()),"publication operands")
            need(word(source,CHANNEL+0x90)==3 and word(target,CHANNEL+0x90)==4 and word(source,CHANNEL+0x88)==3
                 and word(source,CHANNEL+0x80)==16 and struct.unpack("<4Q",memory(source,CHANNEL,32))==(2,0,16,44),
                 "physical tail transition, selected descriptor and slot")
            wire=memory(source,PAGE,44)
            need(struct.unpack("<BBHHHQQQIB3sI",wire)==(1,1,44,1,257,1,4,pub[9],20,1,bytes(3),zlib.crc32(wire[:40]))
                 and old<pub[9]<=D<pub[9]+1_250_000,"valid successor wire and issue")
            snap=only((e for e in events if e[0]==7 and e[2:4]==(16,1)),"receiver snapshot")
            need(struct.pack("<6Q",*snap[4:])==wire+bytes(4),"protected receive matches physical slot")
            publications.append((interval,[before["ns"],after["ns"]]))
        else:
            need(pc==C and before["cpu"]==0,"CPU0 actual check counter site")
            words=struct.unpack("<4I",memory(source,C,16))
            delta=words[3]&0x3ffffff
            if delta & (1<<25):
                delta-=1<<26
            need(words[:3]==(0xd53be037,0xaa1703e0,0xaa1403e1) and words[3]>>26==0x25 and
                 C+12+4*delta==check_at,"CNTPCT -> X23 -> X0 -> check_at")
            operand=little(reply(target,"p17"))
            need(interval[0]<=operand<=interval[1] and little(reply(source,"p15"))==1 and
                 little(reply(source,"p19"))==60,"architectural operand and calibrated clock")
            if little(reply(source,"p14"))==1 and operand==c:
                checks.append([before["ns"],after["ns"]])
    p,p_ns=only(publications,"seq4 store")
    c_ns=only(checks,"matching opening MRS")
    B,A=pub[2:4]
    need(B<=p[0]<=p[1]<=A,"guest B/A contain measured store interval")
    queued=events.index(pub)<events.index(fault)
    need(head[5:8]==((1,16,44) if queued else (0,0,0)) and
         (p_ns[1]<=c_ns[0] if queued else c_ns[1]<=p_ns[0]),"counter and serialized queue order")
    exposed=[r for r in loans if r[4]==16]
    need([(r[1],r[2],r[3]) for r in exposed]==[(1,0,33),(1,0,34),(0,1,35),(0,1,36)] and
         [r[5] for r in exposed[1:3]]==[44,44],"four ordinary seq4 operations")
    return dict(policy=policy, P_ns=p_ns, C_ns=c_ns, P_ticks=p, C=c,D=D,B=B,A=A,
                P_minus_D=[n-D for n in p],C_minus_D=c-D,
                C_minus_P=[c-p[1],c-p[0]], opening_head=list(head[5:8]),
                output_fall_ticks=list(fall[2:4]), exact_release=p[0]==p[1]==c==D)

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs",type=Path,nargs="+")
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    results=[score(*load(run)) for run in args.runs]
    text=json.dumps(results,indent=2)+"\n"
    if args.out:
        args.out.write_text(text)
    print(text,end="")
