"""Mutate copies of one retained control packet and check the offline oracle."""
import argparse
import copy
import json
from pathlib import Path
from replay import CHANNEL, PAGE, load, score, tick_interval

def replace_rsp(protocol, command, match, replacement):
    rows=[r for r in protocol if r[0]=="rsp" and r[1]==command and r[2]==match]
    if len(rows)!=1:
        raise RuntimeError(f"ambiguous mutation target {command}")
    rows[0][2]=replacement

def le(value):
    return value.to_bytes(8,"little").hex()

def test(run):
    original=load(run)
    reference=score(*original)
    P=reference["P_ns"]
    C=reference["C_ns"]
    pc=0x402061b8+(4 if reference["policy"]=="rr" else 0)
    checks={}
    def change(name):
        meta,proto,uart,out=copy.deepcopy(original)
        if name=="unchanged_tail":
            replace_rsp(proto,f"m{CHANNEL+0x90:x},8",le(4),le(3))
        elif name=="wrong_cell":
            replace_rsp(proto,f"m{CHANNEL+0x80:x},8",le(16),le(12))
        elif name=="wrong_pc":
            replace_rsp(proto,"p20",le(pc),le(pc-4))
        elif name=="bad_wire_crc":
            cmd=f"m{PAGE:x},2c"
            old=next(r[2] for r in proto if r[0]=="rsp" and r[1]==cmd)
            replace_rsp(proto,cmd,old,old[:-2]+f"{int(old[-2:],16)^1:02x}")
        elif name=="wrong_cpu":
            begin=next(i for i,r in enumerate(proto) if r[:2]==["rsp","p20"] and r[2]==le(pc))
            row=proto[begin-1]
            if row[:2]!=["rsp","qThreadExtraInfo,02"]:
                raise RuntimeError("missing actual producer CPU")
            row[2]=row[2].replace("4350552331","4350552330")
        elif name=="forged_P_at_deadline":
            for kind,cmd,resp in proto:
                if kind=="qmp" and cmd["execute"]=="qom-get" and resp.get("return") in P:
                    resp["return"]=reference["D"]*16+P.index(resp["return"])
        elif name=="wrong_C_clock":
            for kind,cmd,resp in proto:
                if kind=="qmp" and cmd["execute"]=="qom-get" and resp.get("return") in C:
                    resp["return"]+=16
        elif name=="changed_clock_profile":
            meta["argv"][meta["argv"].index("-icount")+1]="shift=1,align=off,sleep=off"
        elif name=="wrong_C_register":
            replace_rsp(proto,"p17",le(reference["C"]),le(reference["C"]+1))
        elif name=="missing_fall":
            uart=b"\n".join(l for l in uart.split(b"\n") if not(l.startswith(b"NATIVE SAFETY EVENT 2 ")
                             and l.split()[7:9]==[b"1",b"0"]))
        elif name=="terminal_high":
            out=bytes.fromhex(le(1))
        elif name=="clock_observer_digest":
            meta["observer_so"]="f"*64
        elif name=="unacknowledged_store_breakpoint":
            replace_rsp(proto,f"Z1,{pc:x},4","OK","E22")
        elif name=="unauthenticated_receiver":
            uart=uart.replace(b"PEER ELF 23dc32f7",b"PEER ELF 03dc32f7")
        elif name=="opening_service_error":
            lines=uart.splitlines(keepends=True)
            opening=next(i for i,l in enumerate(lines) if l.startswith(b"NATIVE SAFETY EVENT 17 ")
                         and l.split()[5]==str(reference["C"]).encode())
            old=lines[opening+1]
            uart=uart.replace(old,old.replace(b" 1 60 1 0 ",b" 1 60 1 7 "))
        elif name=="retained_published_page":
            uart=uart.replace(b"NATIVE LOAN PAGE 0 0 0 0",b"NATIVE LOAN PAGE 0 2 16 44")
        else:
            raise KeyError(name)
        return meta,proto,uart,out
    for name in ("unchanged_tail","wrong_cell","wrong_pc","bad_wire_crc","wrong_cpu",
                 "forged_P_at_deadline","wrong_C_clock","changed_clock_profile",
                 "wrong_C_register","missing_fall","terminal_high","clock_observer_digest",
                 "unacknowledged_store_breakpoint","unauthenticated_receiver","opening_service_error",
                 "retained_published_page"):
        packet=change(name)
        try:
            score(*packet)
        except ValueError as failure:
            checks[name]=str(failure)
        else:
            raise RuntimeError(f"accepted control {name}")
    if tick_interval(31,32)!=[1,2]:
        raise RuntimeError("tick-edge interval collapsed")
    return {"policy":reference["policy"],"rejected":checks,"edge_interval":[1,2]}

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs",nargs="+",type=Path)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    text=json.dumps([test(run) for run in args.runs],indent=2)+"\n"
    if args.out:
        args.out.write_text(text)
    print(text,end="")
