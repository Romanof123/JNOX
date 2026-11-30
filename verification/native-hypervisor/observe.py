#!/usr/bin/env python3
"""Run after verify.py, giving its output directory. Requires QEMU TCG and llvm-nm."""
import argparse
import hashlib
import json
import socket
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

class Observer:
    def __init__(self, stream):
        self.stream = stream
        self.regs = {}
        self.cmd("qSupported:multiprocess+;qXfer:features:read+;xmlRegisters=aarch64")
        self.xml("target.xml")

    def cmd(self, command):
        data = command.encode()
        self.stream.sendall(b"$" + data + b"#" + ("%02x" % (sum(data) % 256)).encode())
        while self.stream.recv(1) != b"$":
            pass
        data = bytearray()
        while (b := self.stream.recv(1)) != b"#":
            if not b:
                raise EOFError()
            data.extend(b)
        checksum = self.stream.recv(2, socket.MSG_WAITALL)
        assert int(checksum, 16) == sum(data) % 256
        self.stream.sendall(b"+")
        return data.decode()

    def xml(self, name):
        offset = 0
        chunks = []
        while True:
            part = self.cmd(f"qXfer:features:read:{name}:{offset:x},400")
            chunks.append(part[1:])
            offset += len(part) - 1
            if part[0] == "l":
                break
        for node in ET.fromstring("".join(chunks).replace("xi:include","include")).iter():
            if node.tag.endswith("include"):
                self.xml(node.attrib["href"])
            if node.tag == "reg":
                number = int(node.get("regnum", len(self.regs)))
                self.regs[node.attrib["name"].upper()] = number

    def reg(self, name):
        value = self.cmd(f"p{self.regs[name]:x}")
        return int.from_bytes(bytes.fromhex(value), "little")

    def stop(self, address, mode):
        assert self.cmd(f"Z1,{address:x},4") == "OK"
        reply = self.cmd("c")
        assert reply.startswith(("T05", "S05")), reply
        assert self.cmd(f"z1,{address:x},4") == "OK"
        assert (self.reg("PC"), self.reg("CPSR") & 15) == (address, mode)

    def mem(self, address, size):
        return int.from_bytes(bytes.fromhex(self.cmd(f"m{address:x},{size:x}")), "little")

def symbols(path):
    rows = subprocess.check_output(["llvm-nm", "-n", path], text=True).splitlines()
    return {r[2]: int(r[0],16) for line in rows if len(r := line.split()) == 3}

def sample(r, app):
    return [r.mem(app[k], n) for k,n in (("sensor_argc",4),("sensor_count",4),("sensor_yields",4),("sensor_sum",8))]

def observe(r, host, kernel, app):
    results = []
    sentinel = 0x4bfff000
    for epoch in (1, 2):
        r.stop(host["hv_guest_eret"], 9)
        assert r.reg("ELR_EL2") == kernel["_start"] and r.reg("SPSR_EL2") & 15 == 5
        assert r.reg("VTTBR_EL2") & 0xfffffffff000 == host["HV_STAGE2_ROOT"]
        assert r.reg("HCR_EL2") & 1 and r.mem(sentinel,8) == 0
        assert r.mem(host["HV_STAGE2_ROOT"] + 8, 8) & 3 == 3
        if epoch == 1:
            assert r.cmd(f"M{sentinel:x},8:6163636570743439") == "OK"
        r.stop(app["_start"], 0)
        assert sample(r, app) == [0,0,0,0]
        svc = app["_start"] + 0x24
        r.stop(svc, 0)
        assert r.mem(svc,4) == 0xd4094021 and r.reg("X8") == 1 and r.reg("X0") == 43
        values = sample(r, app)
        assert values == [5,16,4,3960]
        r.stop(kernel["native_el0_vectors"] + 0x400, 5)
        assert r.reg("ELR_EL1") == svc + 4 and r.reg("SPSR_EL1") & 15 == 0
        assert r.reg("ESR_EL1") >> 26 == 0x15 and r.reg("ESR_EL1") & 0xffff == 0x4a01
        r.stop(host["hv_lower_irq"], 9)
        pc = r.reg("ELR_EL2")
        assert r.reg("SPSR_EL2") & 15 == 5
        park = (0xD503205F, 0x17FFFFFF)
        nearby = [r.mem(pc+0x08000000+i,4) for i in (-4,0,4)]
        assert tuple(nearby[:2]) == park or tuple(nearby[1:]) == park
        timer = r.reg("CNTHP_CTL_EL2")
        assert timer & 7 == 5
        if epoch == 1:
            assert r.mem(sentinel,8) == int.from_bytes(b"accept49","little")
        r.stop(host["hv_return_to_host"], 9)
        results.append(dict(epoch=epoch, exit=43, svc=hex(svc), irq_saved_pc=hex(pc),
                            timer_ctl=timer, argc_count_yields_sum=values))
    return results

def main():
    p=argparse.ArgumentParser()
    p.add_argument("gate",type=Path)
    args=p.parse_args()
    host=args.gate/"host-target/aarch64-unknown-none-softfloat/release/jnox-hypervisor"
    guest=args.gate/"guest/kernel.elf"
    app=args.gate/"guest/app.elf"
    with tempfile.TemporaryDirectory() as tmp:
        sock=Path(tmp)/"rsp"
        cmd=["qemu-system-aarch64","-M","virt,virtualization=on,gic-version=2","-cpu","cortex-a72",
             "-m","256M","-smp","1","-accel","tcg","-nodefaults","-display","none","-monitor","none",
             "-serial","file:"+tmp+"/uart","-S","-gdb",f"unix:{sock},server=on,wait=off",
             "-kernel",str(host),"-fw_cfg","name=opt/org.jnox/guest-elf,file="+str(guest)]
        proc=subprocess.Popen(cmd)
        try:
            with socket.socket(socket.AF_UNIX) as stream:
                stream.settimeout(15)
                for _ in range(200):
                    if sock.exists(): break
                    time.sleep(.02)
                stream.connect(str(sock))
                results=observe(Observer(stream),symbols(host),symbols(guest),symbols(app))
                print(json.dumps(dict(epochs=results,sha256={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in (host,guest,app)}),indent=2))
        finally:
            proc.terminate()
            proc.wait(timeout=5)
if __name__ == "__main__":
    main()
