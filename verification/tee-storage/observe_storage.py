"""Cold boot one named profile. Optionally trace every SMC and the trusted timer samples."""
import argparse
import json
from pathlib import Path
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

from oracle import CASES, LEGACY_CASES, VERSION, check, foreground_checksum, uart, verify

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"tee-smc"))
from gdb_remote import Remote
from observe import symbols
from build import sha

MASK=(1<<64)-1
PRIVATE_COMPLETE=0xc3004a01


def timer_site(elf):
    listing=subprocess.check_output(["aarch64-linux-gnu-objdump","-d","--disassemble=tee_storage_call",elf],text=True)
    hits=re.findall(r"^\s*([0-9a-f]+):\s+([0-9a-f]{8})\s+mrs\s+(x\d+),\s*cntpct_el0\b",
                    listing,re.IGNORECASE|re.MULTILINE)
    check(len(hits)==1,"one linked physical-counter instruction in tee_storage_call")
    pc,opcode,reg=hits[0]
    return int(pc,16),int(opcode,16).to_bytes(4,"little").hex(),reg.upper()


def signed(value):
    return value-(1<<64) if value>>63 else value


def linked_sites(images,points):
    sites={}
    for project in ("monitor","tee","kernel"):
        elf=images/(project+".elf")
        data=elf.read_bytes()
        off,=struct.unpack_from("<Q",data,32)
        size,count=struct.unpack_from("<HH",data,54)
        for name,pc in points.items():
            owner="monitor" if name.startswith("monitor_") else "kernel" if name.startswith("jnox_") else "tee"
            if owner!=project:
                continue
            for i in range(count):
                kind,flags,start,va,_,length,_,_=struct.unpack_from("<II6Q",data,off+i*size)
                if kind==1 and flags&1 and va<=pc and pc+4<=va+length:
                    file_offset=start+pc-va
                    sites[name]={"elf":project+".elf","pc":pc,"file_offset":file_offset,
                                 "instruction":data[file_offset:file_offset+4].hex()}
                    break
    check(set(sites)==set(points),"all architectural checkpoints in executable ELF segments")
    return sites


def trace(r,images,kind,result,out,cases):
    mon="monitor_smc_entry monitor_enter_secure monitor_return_normal monitor_fault monitor_bad_handoff"
    tee="tee_entry tee_return_smc tee_exception_park tee_panic_park"
    ker="jnox_tee_smc jnox_tee_resume"
    if kind=="storage":
        ker+=" jnox_tee_storage_smc jnox_tee_storage_resume"
    points={**symbols(images/"monitor.elf",mon),**symbols(images/"tee.elf",tee),**symbols(images/"kernel.elf",ker)}
    if kind=="storage":
        counter_pc,opcode,counter_reg=timer_site(images/"tee.elf")
        points["counter_readback"]=counter_pc+4
        progress=symbols(images/"kernel.elf","jnox_tee_storage_progress")["jnox_tee_storage_progress"]
    inverse={pc:n for n,pc in points.items()}
    check(len(points)==len(inverse),"distinct linked breakpoints")
    result["symbols"]={n:hex(v) for n,v in points.items()}
    result["linked_sites"]=linked_sites(images,dict(points,**({"trusted_counter":counter_pc} if kind=="storage" else {})))
    pc=r.get("PC")
    check(pc==0 and r.get("CPSR")&15==13,"EL3 reset at zero")
    for address in inverse:
        r.breakpoint(address,True)

    def advance():
        nonlocal pc
        if pc in inverse:
            previous=pc
            r.breakpoint(previous,False)
            pc=r.run("s")
            r.breakpoint(previous,True)
            if pc in inverse:
                return
        pc=r.run("c")

    def expect(name,level,*keys,insn=None):
        advance()
        observed={"at":inverse.get(pc,hex(pc)), "pc":pc, "pstate":r.get("CPSR"),
                  "opcode":r.request(f"m{pc:x},4")}
        observed.update({key:r.get(key) for key in keys})
        with (out/"events.jsonl").open("a",encoding="ascii") as f:
            f.write(json.dumps(observed)+"\n")
        check(observed["at"]==name and (observed["pstate"]>>2)&3==level,f"{name} at EL{level}: {observed}")
        if insn:
            check(observed["opcode"]==insn,f"{name} instruction")
        return observed

    def el3(name,ns,elr,exception=False):
        fields=["SCR_EL3","ELR_EL3","SPSR_EL3"]
        if exception:
            fields.append("ESR_EL3")
        regs=expect(name,3,*fields,insn=None if exception else "e0039fd6")
        check(regs["SCR_EL3"]&1==ns and regs["ELR_EL3"]==elr and regs["SPSR_EL3"]&15==5,
              f"{name} security selection, return PC, saved EL1h")
        if exception:
            check(regs["ESR_EL3"]>>26==0x17 and regs["ESR_EL3"]&0xffff==0,"SMC64 #0 syndrome")

    args_regs=[f"X{i}" for i in range(8)]
    rows=[]
    result["calls"]=rows
    for name in ["version"]+([v[0] for v in cases] if kind=="storage" else []):
        is_version=name=="version"
        smc="jnox_tee_smc" if is_version else "jnox_tee_storage_smc"
        resume="jnox_tee_resume" if is_version else "jnox_tee_storage_resume"
        caller=expect(smc,1,*args_regs,insn="030000d4")
        row={"case":name,"caller":pc,"args":[caller[k] for k in args_regs]}
        rows.append(row)
        if name in ("direct-begin","direct-busy"):
            raw=bytes.fromhex(r.request(f"m{progress:x},8"))
            words=[int.from_bytes(raw[i:i+4],"little") for i in (0,4)]
            row["non_secure_progress"]={"address":progress,"words":words}
            check(words==([0,0] if name=="direct-begin" else [25,foreground_checksum()]),"NS foreground RAM")
        return_pc=pc+4
        el3("monitor_smc_entry",1,return_pc,True)
        el3("monitor_enter_secure",0,points["tee_entry"])
        entry=expect("tee_entry",1,*args_regs)
        check([entry[k] for k in args_regs]==row["args"],"unmodified secure input arguments")
        if not is_version:
            sample=expect("counter_readback",1,counter_reg)
            check(r.request(f"m{counter_pc:x},4")==opcode,"physical timer instruction bytes")
            row["counter"]=sample[counter_reg]
            row["counter_instruction"]={"pc":counter_pc,"register":counter_reg,"opcode":opcode}
            if "CNTFRQ_EL0" in r.registers or "CNTFRQ" in r.registers:
                freq=r.get("CNTFRQ_EL0" if "CNTFRQ_EL0" in r.registers else "CNTFRQ")
                check(freq==62500000,"62.5 MHz secure timer")
                result["cntfrq_hz"]=freq
        reply=expect("tee_return_smc",1,*args_regs[:5],insn="030000d4")
        secure_reply=[signed(reply["X1"]),reply["X2"],reply["X3"],reply["X4"]]
        check(reply["X0"]==PRIVATE_COMPLETE,"private completion FID from secure payload")
        el3("monitor_smc_entry",0,points["tee_return_smc"]+4,True)
        el3("monitor_return_normal",1,return_pc)
        returned=expect(resume,1,*args_regs[:4])
        row["reply"]=[signed(returned["X0"]),returned["X1"],returned["X2"],returned["X3"]]
        row["returned"]=pc
        check(pc==return_pc and row["reply"]==secure_reply,"original NS caller and secure/public tuple")
        if is_version:
            check(row["args"]==[VERSION]+[0]*7 and row["reply"]==[0,1,0,0],"VERSION regression")
    if kind=="storage":
        verify(rows[1:],counter=True,cases=cases)
    finished=threading.Event()
    def stop_at_ready():
        while not finished.wait(.01):
            if b"JNOX M1 READY\n" in (out/"uart.bin").read_bytes().replace(b"\r",b""):
                r.sock.sendall(b"\x03")
                return
    watcher=threading.Thread(target=stop_at_ready,daemon=True)
    watcher.start()
    try:
        advance()
        check(pc not in inverse and r.get("CPSR")&15==5 and pc>=0x40200000,"no extra crossing before kernel READY")
    finally:
        finished.set()
        watcher.join(1)


def run(a,result):
    images=a.images.resolve()
    build_manifest=json.loads((images/"manifest.json").read_text())
    manifest=build_manifest["profiles"][a.profile]
    contract=build_manifest.get("storage_contract","legacy")
    check(contract in ("legacy","backend-failure"),"recognized storage contract")
    cases=LEGACY_CASES if contract=="legacy" else CASES
    profile=images/a.profile
    result["sha256"]={n:sha(profile/n) for n in manifest["sha256"]}
    check(result["sha256"]==manifest["sha256"],"exact build inputs")
    out=a.out.resolve()
    qemu=Path(shutil.which("qemu-system-aarch64")).resolve()
    result.update(qemu_version=subprocess.check_output([qemu,"--version"],text=True).splitlines()[0],qemu_sha256=sha(qemu),
                  storage_contract=contract,observer_sha256={n:sha(HERE/n) for n in ("observe_storage.py","oracle.py","acceptance.md","failure-acceptance.md",
                                 "build.py","../tee-smc/gdb_remote.py","../tee-smc/observe.py","../tee-smc/pack_flash.py")})
    with tempfile.TemporaryDirectory() as temp:
        sock=Path(temp)/"gdb"
        cmd=[str(qemu),"-M","virt-6.2,secure=on,virtualization=off,gic-version=2",
             "-cpu","cortex-a72,cntfrq=62500000","-smp","1","-m","128M","-accel","tcg,thread=single",
             "-icount","shift=0,align=off,sleep=off","-nodefaults","-nic","none","-display","none",
             "-monitor","none","-no-reboot","-serial","file:"+str(out/"uart.bin"),
             "-bios",str(profile/"combined.bin"),"-device","loader,file="+str(profile/"kernel.elf")]
        if a.trace:
            cmd+=["-S","-gdb",f"unix:{sock},server=on,wait=off"]
        result["argv"]=[v.replace(str(sock),"<private-socket>") for v in cmd]
        with (out/"qemu.stderr").open("wb") as errors:
            proc=subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=errors,stderr=errors)
            try:
                if a.trace:
                    while not sock.exists():
                        check(proc.poll() is None,"QEMU startup")
                        time.sleep(.01)
                    with socket.socket(socket.AF_UNIX) as conn:
                        conn.connect(str(sock))
                        trace(Remote(conn),profile,a.profile,result,out,cases)
                else:
                    serial=out/"uart.bin"
                    while not serial.exists() or b"JNOX M1 READY\n" not in serial.read_bytes().replace(b"\r",b""):
                        check(proc.poll() is None,"QEMU exited before UART READY")
                        time.sleep(.01)
            finally:
                proc.terminate()
                try:
                    proc.wait(3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
    raw=(out/"uart.bin").read_bytes()
    result["uart_sha256"]=sha(out/"uart.bin")
    rows=uart(raw,a.profile,cases=cases)
    if a.trace and a.profile=="storage":
        for observed,printed in zip(result["calls"][1:],rows):
            check(observed["args"]==printed["args"] and observed["reply"]==printed["reply"]
                  and printed["before"]<=observed["counter"]<=printed["after"],"UART vs actual secure call")
    result["uart_calls"]=len(rows)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--images",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--profile",choices=("version","storage"),required=True)
    p.add_argument("--trace",action="store_true")
    a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=False)
    result={"profile":a.profile,"trace":a.trace,"verdict":"FAIL"}
    def watchdog(*_):
        raise TimeoutError("90-second external host watchdog")
    signal.signal(signal.SIGALRM,watchdog)
    signal.alarm(90)
    try:
        run(a,result)
        result["verdict"]="PASS"
    except Exception as exc:
        result["error"]=f"{type(exc).__name__}: {exc}"
    finally:
        signal.alarm(0)
        (a.out/"result.json").write_text(json.dumps(result,indent=2)+"\n")
    print(a.profile,result["verdict"],result.get("error",""))
    return int(result["verdict"]!="PASS")


if __name__=="__main__":
    raise SystemExit(main())
