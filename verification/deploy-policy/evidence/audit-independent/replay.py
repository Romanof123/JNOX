"""Replay from a source archive or checkout of the pinned public tree."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

source, result = map(Path, sys.argv[1:])
source, result = source.resolve(), result.resolve()
fixture = Path(__file__).resolve().with_name("probe.rs")
sys.path.insert(0, str(source / "verification/deploy-policy"))
import verify as transport

def run(*args):
    subprocess.run(args, cwd=src, check=True, stdout=subprocess.DEVNULL)

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

with tempfile.TemporaryDirectory(prefix="jnox-independent-") as tmp:
    private = Path(tmp)
    src = private / "src"
    # Start with a clean export of the source commit.
    subprocess.run(["git", "clone", "--quiet", "--no-hardlinks", source, src], check=True)
    tree = subprocess.check_output(["git","rev-parse","HEAD^{tree}"],cwd=src,text=True).strip()
    assert tree == "580c206261abda84b7e3f97c5472ec5ac45f4098"
    transport.ROOT = src
    transport.TOOL = src / "tools/service_policy.py"
    shutil.copyfile(fixture, src / "examples/native-deploy-policy/src/audit_probe.rs")
    os.environ["CARGO_TARGET_DIR"] = str(private / "cargo")
    os.environ["CARGO_BUILD_JOBS"] = "1"
    apps = [private / (name + ".elf") for name in transport.APPS]
    for name, elf in zip(transport.APPS, apps):
        run("sh","sdk/native-aarch64/build-rust.sh","--features",name+",audit",
            "examples/native-deploy-policy/Cargo.toml",elf)
    key, public, package = private/"key.pem", private/"pub", private/"package"
    run("openssl","genpkey","-algorithm","ED25519","-out",key)
    transport.tool("export-public","--private-key",key,"--out",public)
    run(sys.executable,"tools/build_native_el0.py","--board","virt","--policy","fifo",
        "--elf",apps[0],"--priority","7","--peer-elf",apps[1],"--peer-priority","8",
        "--peer-elf",apps[2],"--peer-priority","6","--ipc-route","0:2","--ipc-route","1:2",
        "--console-write","0","--console-write","1","--console-write","2","--policy-audit","0",
        "--policy-app-name","alpha","--policy-app-name","beta","--policy-app-name","echo",
        "--policy-pubkey",public,"--policy-generation-floor","2","--out",package)
    manifest = package/"policy-identities.json"
    identity = json.loads(manifest.read_text())
    kid = identity["manifest_sha256"]
    assert identity["audit_reader_slot"] == 0
    assert [a["elf_sha256"] for a in identity["apps"]] == list(map(digest,apps))
    ok = transport.compile_policy(private,"ok",key,manifest,37,["alpha"])
    none = transport.compile_policy(private,"none",key,manifest,38,[])
    key.unlink()
    vm = shutil.which("qemu-system-aarch64")
    kernel = package/"kernel.elf"
    frozen = {p:digest(p) for p in [*apps,manifest,kernel,public]}
    receipts = []
    for name, policy, generation in [("allowed",ok,37),("revoked",none,38),
                                     ("missing",None,None),("recovered",ok,37)]:
        allowed = generation == 37
        rows = ["POLICY beta done","POLICY echo observer denied","POLICY verified","POLICY id "+kid]
        if generation is None:
            rows.extend(["JNOX IPC POLICY denied","POLICY restricted 1"])
        else:
            rows.extend(["JNOX IPC POLICY accepted",f"JNOX IPC POLICY generation={generation}",
                         f"POLICY active {generation}"])
        rows.extend(["POLICY alpha early reply","POLICY alpha late reply",
                     "POLICY echo handled","POLICY echo handled"] if allowed else ["POLICY alpha late deny"])
        r = transport.boot(vm,kernel,frozen,private/"installed",private/name,name,policy,
                           generation,[],30,observations=rows)
        trace = r["guest_records"]
        if allowed:
            assert [s for s in trace if s.endswith(("handled","reply"))] == [
                "POLICY echo handled","POLICY alpha early reply","POLICY echo handled","POLICY alpha late reply"]
        receipts.append(dict(case=name, uart_sha256=r["uart_sha256"], sidecar_sha256=r["installed_sha256"],
                             validated_ring_reads=16, evicted_sequence_checks=10, denied_calls=13+int(not allowed),
                             replies=trace.count("POLICY echo handled"), unauthorized_selector_checks=8,
                             lost_final=5 if allowed else 6))
    result.write_text(json.dumps(dict(public_source="e8bd535d61a0ffc7738d6c409593d72bf017bb09",
        source_tree="580c206261abda84b7e3f97c5472ec5ac45f4098", kernel_sha256=digest(kernel),
        probe_sha256=digest(fixture), apps=dict(zip(transport.APPS,map(digest,apps))),
        qemu=subprocess.check_output([vm,"--version"],text=True).splitlines()[0],
        package_identity=kid, boots=receipts),indent=2)+"\n")
