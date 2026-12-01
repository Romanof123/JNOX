"""Build the secure boot verification profiles from three explicit source checkouts."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tee-smc"))
from pack_flash import pack


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_command(root):
    cmd=["git","-c",f"safe.directory={root}","-C",root]
    pointer=root/".git"
    if pointer.is_file():
        target=pointer.read_text().removeprefix("gitdir: ").strip()
        if os.name=="posix" and re.match(r"^[a-zA-Z]:[/\\]",target):
            gitdir=subprocess.check_output(["wslpath","-u",target],text=True).strip()
            cmd += ["--git-dir",gitdir,"--work-tree",root]
    return cmd


def git(root,*args):
    return subprocess.check_output([*git_command(root),*args],text=True).strip()


def source(root, project, revision, dest):
    tracked = (["arch/aarch64", "kernel", "rust-toolchain.toml"] if project == "kernel" else ["."])
    physical=hashlib.sha256()
    changed={}
    endings=[]
    commit=git(root,"rev-parse",revision+"^{commit}")
    entries=git(root,"ls-tree","-r",commit,"--",*tracked).splitlines()
    blobs=[line.split("\t",1)[0].split()[2] for line in entries]
    packed=subprocess.check_output([*git_command(root),"cat-file","--batch"],input=("\n".join(blobs)+"\n").encode())
    cursor=0
    canonical=hashlib.sha256()
    for line in entries:
        metadata,name=line.split("\t",1)
        mode,kind,blob=metadata.split()
        if kind!="blob" or mode not in ("100644","100755"):
            raise ValueError("unexpected Git object "+name)
        end=packed.index(b"\n",cursor)
        actual_id,actual_kind,count=packed[cursor:end].decode().split()
        if (actual_id,actual_kind)!=(blob,"blob"):
            raise ValueError("Git batch mismatch "+name)
        expected=packed[end+1:end+1+int(count)]
        cursor=end+int(count)+2
        destination=dest/name
        destination.parent.mkdir(parents=True,exist_ok=True)
        destination.write_bytes(expected)
        destination.chmod(int(mode[-3:],8))
        exported=destination.read_bytes()
        def blob_id(data):
            return hashlib.sha1(f"blob {len(data)}\0".encode()+data).hexdigest()
        if exported!=expected or blob_id(exported)!=blob:
            raise ValueError("exported Git blob mismatch "+name)
        canonical.update((name+"\0"+hashlib.sha256(exported).hexdigest()+"\n").encode())
        path=root/name
        if not path.is_file():
            changed[name]=None
            continue
        raw=path.read_bytes()
        raw_sha=hashlib.sha256(raw).hexdigest()
        physical.update((name+"\0"+raw_sha+"\n").encode())
        if blob_id(raw)!=blob:
            if b"\0" not in raw and blob_id(raw.replace(b"\r\n",b"\n"))==blob:
                endings.append(name)
            else:
                changed[name]=raw_sha
    for name in git(root,"ls-files","-o","--exclude-standard","--",*tracked).splitlines():
        changed[name]=sha(root/name)
    return {"commit":commit,"tree":git(root,"rev-parse",commit+"^{tree}"),
            "files_checked":len(entries),"source_bytes_sha256":physical.hexdigest(),
            "canonical_build_bytes_sha256":canonical.hexdigest(),"build_input":"verified Git blobs",
            "working_tree_crlf_only_files":len(endings),"working_tree_other_differences":changed}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("kernel","monitor","tee","out"):
        p.add_argument("--"+name,required=True,type=Path)
    for name in ("kernel","monitor","tee"):
        p.add_argument("--"+name+"-rev",default="HEAD")
    p.add_argument("--storage-contract",choices=("backend-failure","legacy"),default="backend-failure")
    p.add_argument("--media-profile", action="store_true",
                   help="also build the read-only virtio disk caller with the storage firmware")
    p.add_argument("--host-tests",action="store_true",help="run both standalone firmware suites on their canonical exported inputs")
    a=p.parse_args()
    if a.media_profile and a.storage_contract == "legacy":
        p.error("the media profile requires the backend-failure firmware contract")
    out=a.out.resolve()
    out.mkdir(parents=True,exist_ok=False)
    roots={k:getattr(a,k).resolve(strict=True) for k in ("kernel","monitor","tee")}
    if len(set(roots.values()))!=3 or any(parent in child.parents for parent in roots.values() for child in roots.values()):
        raise ValueError("pass three separate, non-nested repository roots")
    env={k:v for k,v in os.environ.items() if not k.startswith("JNOX_")}
    env.update(RUSTUP_TOOLCHAIN="1.95.0",CARGO_BUILD_JOBS="1",CARGO_NET_OFFLINE="true")
    if shutil.which("cargo",path=env["PATH"]) is None:
        env["PATH"]=str(Path.home()/".cargo/bin")+os.pathsep+env["PATH"]
    manifest={"sources":{k:source(v,k,getattr(a,k+"_rev"),out/"sources"/k) for k,v in roots.items()},
              "storage_contract":a.storage_contract,"profiles":{}}
    for tool in ("rustc","cargo"):
        manifest[tool]=subprocess.check_output([tool,"--version"],env=env,text=True).strip()
    if a.host_tests:
        host_dir=out/"host"
        host_dir.mkdir()
        manifest["host_tests"]={}
        for project in ("tee","monitor"):
            for mode in ("ordinary","storage"):
                cmd=["cargo","test","--release","--locked","--offline","--lib","--target",
                     "x86_64-unknown-linux-gnu","--target-dir",str(out/"target"/("host-"+project))]
                if mode=="storage":
                    cmd+=["--features","storage-bench"]
                name=project+"-"+mode
                log_path=host_dir/(name+".log")
                with log_path.open("wb") as log:
                    subprocess.run(cmd,cwd=out/"sources"/project,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
                summary=re.search(r"test result: ok\. (\d+) passed; 0 failed",log_path.read_text())
                if not summary or int(summary[1])==0:
                    raise ValueError("no successful unit tests for "+name)
                manifest["host_tests"][name]={"argv":cmd,"passed":int(summary[1]),"sha256":sha(log_path)}
    kernel_features = {"version": "tee-probe", "storage": "tee-storage-bench"}
    if a.media_profile:
        kernel_features["media"] = "tee-media-bench"
    for kind, kernel_feature in kernel_features.items():
        dest=out/kind
        dest.mkdir()
        profile={"features":{},"sha256":{}}
        manifest["profiles"][kind]=profile
        for key in ("monitor","tee","kernel"):
            cwd=out/"sources"/key
            if key=="kernel":
                cwd=cwd/"kernel"
            binary="jnox-"+key
            features = kernel_feature if key == "kernel" else (
                None if kind == "version" else "storage-bench")
            profile["features"][key]=features
            target=out/"target"/key
            cmd=["cargo","build","--locked","--offline","--release","-j","1","--target",
                 "aarch64-unknown-none","--target-dir",target,"--bin",binary]
            if features:
                cmd+=["--features",features]
            with (dest/(key+".log")).open("wb") as log:
                subprocess.run(cmd,cwd=cwd,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
            elf=dest/(key+".elf")
            shutil.copyfile(target/"aarch64-unknown-none"/"release"/binary,elf)
            profile["sha256"][elf.name]=sha(elf)
        bios=dest/"combined.bin"
        bios.write_bytes(pack(dest/"monitor.elf",dest/"tee.elf"))
        profile["sha256"][bios.name]=sha(bios)
        (out/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
    print(json.dumps(manifest["profiles"],indent=2))


if __name__=="__main__":
    main()
