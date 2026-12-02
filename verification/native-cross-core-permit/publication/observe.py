"""Observe one linked seq4 STLR and the real opening counter on a frozen guest."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import signal
import socket
import struct
import subprocess
import tempfile
import time

from gdb_remote import Remote, require

ELFS = {"fifo": "0ad8ba0848b6078fddc59b948aee9563e092455f41f83d8c7a52cc952d3d69f3",
        "rr": "7c4e72a0cdf1e575c2e7956ce46f574a371e7800dc345ec785c0eb8d6612d608"}
QEMU = "0a63468782d096485932acf6aa0a69d358b3e3a6f68f655e960e9f5e3fc578d8"
SOURCE = "1d41e5d87dffd49083e428e217b7aef9a691fbe7e01e19b61d119922979b2e2a"

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def only(values):
    values = list(values)
    require(len(values) == 1, f"needed one match, got {len(values)}")
    return values[0]

def layout(elf):
    nm = subprocess.check_output(["aarch64-linux-gnu-nm", "-n", elf], text=True)
    def symbol(part):
        return only(int(l.split()[0], 16) for l in nm.splitlines() if part in l)
    return {"P": symbol("7LoanIpc7publish17")+0x11c,
            "C": symbol("6safety7service17")+0x7c,
            "check_at": symbol("7Session8check_at17"),
            "channel": symbol("5loans7CHANNEL17"),
            "page": symbol("jnox_native_loan_pages"),
            "watch": symbol("jnox_permit_mapping_event_cpu")+12,
            "log": symbol("6safety3LOG17"), "used": symbol("6safety4USED17"),
            "device": symbol("jnox_virtual_permit_enable")}

def capture(args, evidence, raw):
    run = args.run.resolve()
    rec = json.loads((run/"launch.json").read_bytes())
    elf = run/"kernel.elf"
    policy = rec["policy"]
    qemu = Path(rec["argv"][0])
    require(digest(elf) == ELFS[policy] == rec["kernel_sha256"] and
            digest(qemu) == QEMU == rec["qemu_sha256"] and rec["source_patch"] == SOURCE and
            rec["case"] == "arrival-same", "pinned boot")
    symbols = layout(elf)
    evidence.update(policy=policy, kernel=digest(elf), qemu=digest(qemu), source_patch=SOURCE,
                    observer_so=digest(args.plugin), layout=symbols)
    # Short filesystem socket names, owner-only directory, transient control only.
    with tempfile.TemporaryDirectory(prefix="p401-") as directory:
        tmp = Path(directory)
        q, g = tmp/"q", tmp/"g"
        argv = [str(qemu), "-machine", "virt-6.2,gic-version=2", "-cpu", "cortex-a72,cntfrq=62500000",
                "-smp", "2", "-m", "128M", "-accel", "tcg,thread=single", "-nodefaults", "-display", "none",
                "-monitor", "none", "-no-reboot", "-serial", "file:"+str(args.out/"uart.bin"),
                "-qmp", f"unix:{q},server=on,wait=off", "-kernel", str(elf),
                "-icount", "shift=0,align=off,sleep=off", "-S", "-gdb", f"unix:{g},server=on,wait=off",
                "-plugin", str(args.plugin.resolve())]
        evidence["argv"] = argv
        with (args.out/"qemu.stderr").open("wb") as stderr:
            proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=stderr, stderr=stderr)
            try:
                while not(q.exists() and g.exists()):
                    require(proc.poll() is None, "QEMU startup")
                    time.sleep(.01)
                with socket.socket(socket.AF_UNIX) as qs, socket.socket(socket.AF_UNIX) as gs:
                    qs.settimeout(12)
                    gs.settimeout(35)
                    qs.connect(str(q))
                    gs.connect(str(g))
                    with qs.makefile("rwb", buffering=0) as stream:
                        require("QMP" in json.loads(stream.readline()), "QMP greeting")
                        def qmp(op, **kw):
                            cmd = {"execute": op, "arguments": kw}
                            stream.write((json.dumps(cmd)+"\n").encode())
                            while True:
                                response = json.loads(stream.readline())
                                raw.append(["qmp", cmd, response])
                                if "event" not in response:
                                    require("return" in response, str(response))
                                    return response["return"]
                        qmp("qmp_capabilities")
                        cpus = qmp("query-cpus-fast")
                        for cpu in cpus:
                            cpu["affinity"] = qmp("qom-get", path=cpu["qom-path"], property="mp-affinity")
                        require(sorted((c["cpu-index"], c["affinity"]) for c in cpus)==[(0,0),(1,1)], "vCPU inventory")
                        r = Remote(gs)
                        exchange = r.request
                        def logged(cmd):
                            reply = exchange(cmd)
                            raw.append(["rsp", cmd, reply])
                            return reply
                        r.request = logged
                        evidence["registers"] = {n:r.register(n) for n in ["PC","CPSR","X8","X10","X19","X20","X21","X22","X23","X25"]}
                        def mem(addr, n):
                            data = bytearray()
                            for offset in range(0, n, 512):
                                count = min(512, n-offset)
                                reply = r.request(f"m{addr+offset:x},{count:x}")
                                require(len(reply)==count*2,"complete debugger memory read")
                                data.extend(bytes.fromhex(reply))
                            return bytes(data)
                        def word(addr, n=8):
                            return int.from_bytes(mem(addr,n), "little")
                        def virtual():
                            require(not qmp("query-status")["running"], "all-stop virtual clock")
                            kw = {"path": "/", "property": "permit-observer-virtual-ns"}
                            ns = qmp("qom-get", **kw)
                            require(qmp("qom-get", **kw) == ns, "paused clock moved")
                            return ns
                        def stop(cmd):
                            reply = r.request(cmd)
                            require(reply.startswith("T05"), reply)
                            tid = re.search(r"thread:([\da-f]+);", reply)[1]
                            require(r.request("Hg"+tid) == "OK", "select stopped vCPU")
                            core = bytes.fromhex(r.request("qThreadExtraInfo,"+tid)).decode()
                            return dict(tid=tid, cpu=int(re.search(r"CPU#(\d+)",core)[1]),
                                        pc=r.get("PC"), el=(r.get("CPSR")>>2)&3, virtual_ns=virtual())
                        watch=symbols["watch"]
                        require(r.request(f"Z2,{watch:x},1")=="OK", "seq4 acquire marker")
                        acquire=stop("vCont;c")
                        evidence["acquire"]=acquire
                        require(r.request(f"z2,{watch:x},1")=="OK", "remove marker")
                        acquire["device"]=word(symbols["device"])
                        used=word(symbols["used"])
                        require(0 < used <= 2048,"event extent")
                        journal=mem(symbols["log"],used*80)
                        commits=[list(ev) for ev in struct.iter_unpack("<10Q",journal)
                                 if ev[0]==5 and ev[2:6]==(1,60,2,0)]
                        acquire["commits"]=commits
                        require(acquire["cpu"]==1 and acquire["el"]==1 and acquire["device"]==1 and
                                [e[7] for e in commits]==[1,2,3], "enabled seq3 before seq4")
                        deadline=commits[-1][8]+1_250_000
                        P,C=symbols["P"],symbols["C"]
                        r.breakpoint(P,True)
                        r.breakpoint(C,True)
                        targets={P,C}
                        evidence["steps"]=[]
                        for _ in range(24):
                            if not targets:
                                break
                            before=stop("vCont;c")
                            pc=before["pc"]
                            require(pc in targets and before["el"]==1, "registered instruction")
                            row={"before":before}
                            evidence["steps"].append(row)
                            def registers(names):
                                return {n:r.get(n) for n in names.split()}
                            if pc==P:
                                row["kind"]="store"
                                before["code"]=mem(P-8,16).hex()
                                before["regs"]=registers("X8 X10 X19 X20 X21 X22 X23 X25")
                                channel=symbols["channel"]
                                before["tail"]=word(channel+0x90)
                                before["head"]=word(channel+0x88)
                                before["cell"]=word(channel+0x78+8*(before["tail"]&1))
                                before["slot"]=list(struct.unpack("<4Q",mem(channel,32)))
                                before["frame"]=mem(symbols["page"],44).hex()
                            else:
                                row["kind"]="counter"
                                before["code"]=mem(C,16).hex()
                                before["regs"]=registers("X20 X21 X25")
                            r.breakpoint(pc,False)
                            after=stop("vCont;s:"+before["tid"])
                            row["after"]=after
                            require(after["pc"]==pc+4 and after["cpu"]==before["cpu"] and
                                    after["tid"]==before["tid"],"one selected instruction")
                            if pc==P:
                                after["tail"]=word(symbols["channel"]+0x90)
                                targets.remove(P)
                            else:
                                after["X23"]=r.get("X23")
                                if before["regs"]["X20"]==1 and after["X23"]>=deadline:
                                    targets.remove(C)
                                else:
                                    r.breakpoint(C,True)
                        require(not targets,"both registered events")
                        qmp("cont")
                        uart=args.out/"uart.bin"
                        end=time.monotonic()+20
                        while time.monotonic()<end:
                            if b"NATIVE EL0 EXIT PID 2 73" in uart.read_bytes():
                                break
                            time.sleep(.02)
                        qmp("stop")
                        qmp("pmemsave",val=symbols["device"],size=8,filename=str(args.out/"terminal.bin"))
                        qmp("quit")
                proc.wait(4)
                require(proc.returncode==0, "normal QEMU exit")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(5)
                evidence["qemu_exit"]=proc.returncode

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ["run","plugin","out"]:
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    a.out=a.out.resolve()
    a.out.mkdir(parents=True,exist_ok=False)
    ev,raw={},[]
    def expired(*_):
        raise TimeoutError("90 second experiment budget")
    signal.signal(signal.SIGALRM,expired)
    signal.alarm(90)
    try:
        capture(a,ev,raw)
    except Exception as e:
        ev["error"]=str(e)
        raise
    finally:
        signal.alarm(0)
        (a.out/"capture.json").write_text(json.dumps(ev,indent=2)+"\n")
        with gzip.open(a.out/"protocol.jsonl.gz","wt") as f:
            for entry in raw:
                f.write(json.dumps(entry)+"\n")

if __name__=="__main__":
    main()
