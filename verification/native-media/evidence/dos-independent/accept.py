"""Independent DOS media fixture and AArch64 qualification. Run from an exact JNOX checkout."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys

def require(condition, message):
    if not condition:
        raise ValueError(message)

def run(*args, **kwargs):
    return subprocess.run(list(map(str, args)), check=True, stdout=subprocess.PIPE, **kwargs).stdout

def digest(data):
    return hashlib.sha256(data).hexdigest()

def blob(label, length):
    return hashlib.shake_256(b"juniper/dos492/v1/" + label.encode()).digest(length)

def word(data, pos):
    return int.from_bytes(data[pos:pos+2], "little")

def fixture(folder, fmt):
    path = folder / "volume.raw"
    bits = int(fmt[3:])
    payload = blob(fmt + "-nested", 6757)
    root = blob(fmt + "-root", 163)
    with path.open("xb") as f:
        f.truncate((1440 if bits == 12 else 8192) * 1024)
    run("mkfs.fat", "--invariant", "-F", bits, "-s", 1, "-n", "JUNIPER", path)
    run("mmd", "-i", path, "::/DOCS")
    for name, data in (("ROOT.BIN", root), ("EMPTY.BIN", b""), ("DOCS/HELLO.BIN", payload)):
        source = folder / Path(name).name
        source.write_bytes(data)
        run("mcopy", "-i", path, source, "::/" + name)
    run("mattrib", "-i", path, "+r", "::/ROOT.BIN")
    raw = bytearray(path.read_bytes())
    reserved, fats, sectors = word(raw,14), raw[16], word(raw,22)
    root_start = (reserved + fats * sectors) * 512
    first = root_start + ((word(raw,17)*32+511)//512)*512
    require(raw[13] == 1 and fats == 2, "expected two FATs and 512-byte clusters")
    def addr(cluster):
        return first + (cluster-2)*512
    def find(start, end, name):
        return next(i for i in range(start,end,32) if raw[i:i+11] == name)
    def put(cluster, value, copies=(0,1)):
        for copy in copies:
            pos = (reserved + copy*sectors)*512
            if bits == 12:
                pos += cluster*3//2
                shift = 4 if cluster%2 else 0
                value16 = (word(raw,pos) & ~(0xfff << shift)) | value << shift
            else:
                pos += cluster*2
                value16 = value
            struct.pack_into("<H",raw,pos,value16)
    directory = addr(word(raw,find(root_start,first,b"DOCS       ")+26))
    entry = find(directory,directory+512,b"HELLO   BIN")
    n = (len(payload)+511)//512
    old = word(raw,entry+26)
    require(raw[addr(old):addr(old)+len(payload)] == payload, "source layout")
    chain = [341,682,340,683,574,777]+list(range(900,900+n-6))
    for i, cluster in enumerate(chain):
        pos = reserved*512 + (cluster*3//2 if bits==12 else cluster*2)
        free = ((word(raw,pos) >> (4 if cluster%2 else 0)) & 4095) if bits==12 else word(raw,pos)
        require(free==0,"destination already allocated")
        raw[addr(cluster):addr(cluster)+512] = raw[addr(old+i):addr(old+i)+512]
        raw[addr(old+i):addr(old+i)+512] = bytes(512)
        put(old+i,0)
        put(cluster,chain[i+1] if i+1<n else (1<<bits)-1)
    struct.pack_into("<H",raw,entry+26,chain[0])
    path.write_bytes(raw)
    run("fsck.fat","-n",path)
    require(run("mtype","-i",path,"::/DOCS/HELLO.BIN")==payload,"external input file")
    for kind in ("cycle","mirror"):
        put(chain[0],chain[0],(0,1) if kind=="cycle" else (1,))
        (folder/(kind+".raw")).write_bytes(raw)
        put(chain[0],chain[1])
    return path,payload,root,[addr(c) for c in chain]

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("sha")
    p.add_argument("out",type=Path)
    p.add_argument("--fixtures-only",action="store_true")
    a=p.parse_args()
    require(run("git","rev-parse","HEAD").decode().strip()==a.sha,"revision mismatch")
    a.out=a.out.resolve()
    a.out.mkdir(mode=0o700)
    sys.path.insert(0,str(Path.cwd()/"verification/native-media"))
    if not a.fixtures_only:
        import verify as reader
        import verify_writes as writer
    patch=blob("patch",43)
    env=dict(os.environ,CARGO_TARGET_DIR=str(a.out/"cargo"),CARGO_BUILD_JOBS="1",CARGO_NET_OFFLINE="true",JNOX_MEDIA_WRITE_HEX=patch.hex())
    if not a.fixtures_only:
        for name, package in (("client","examples/native-media-fs"),("service","services/media-fs")):
            run("sh","sdk/native-aarch64/build-rust.sh",package+"/Cargo.toml",a.out/(name+".elf"),env=env)
    report={"revision":a.sha,"profile":"QEMU virt GICv2 Cortex-A72 1 vCPU 128 MiB TCG virtio-blk","patch_sha256":digest(patch),"formats":{}}
    for fmt in ("fat12","fat16"):
        folder=a.out/fmt
        folder.mkdir()
        disk,data,root,pos=fixture(folder,fmt)
        before=disk.read_bytes()
        receipt={"initial_sha256":digest(before),"file_sha256":digest(data),"root_sha256":digest(root),"write_lbas":[pos[0]//512,pos[1]//512]}
        report["formats"][fmt]=receipt
        if a.fixtures_only:
            continue
        qemu=shutil.which("qemu-system-aarch64")
        read=reader.build(a.out,fmt,"read",env)
        reject=reader.build(a.out,fmt,"reject",env)
        reader.boot(folder/"readonly",qemu,read,disk,"read",data,root)
        require(disk.read_bytes()==before,"read-only disk mutation")
        for kind in ("cycle","mirror"):
            damaged=folder/(kind+".raw")
            h=digest(damaged.read_bytes())
            reader.boot(folder/(kind+"-vm"),qemu,reject,damaged,"reject",data,root)
            require(h==digest(damaged.read_bytes()),"damaged disk mutation")
        mode="write"
        kernel=writer.package(a.out,mode,fmt,env)
        measured=writer.capture_writer(folder/"writer",qemu,kernel,disk,mode,patch,protected=True)
        expected=bytearray(before)
        expected[pos[0]+509:pos[0]+512]=patch[:3]
        expected[pos[1]:pos[1]+40]=patch[3:]
        require(disk.read_bytes()==expected,"whole image differs after write")
        updated=data[:509]+patch+data[552:]
        reader.boot(folder/"cold",qemu,read,disk,"read",updated,root)
        for name,wanted in (("ROOT.BIN",root),("EMPTY.BIN",b""),("DOCS/HELLO.BIN",updated)):
            require(run("mtype","-i",disk,"::/"+name)==wanted,"external read failed")
        run("fsck.fat","-n",disk)
        require(disk.read_bytes()==expected,"cold/host check altered disk")
        receipt.update(final_sha256=digest(expected),cold_file_sha256=digest(updated),writer=measured["qmp"],writer_records=measured["records"],readonly_unchanged=True,mirror_rejected=True,cycle_rejected=True,fsck_exit=0,external_files=3)
    (a.out/"receipt.json").write_text(json.dumps(report,indent=2)+"\n")

if __name__=="__main__":
    main()
