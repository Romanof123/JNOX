"""Run in Linux build environment: python3 independent.py CHECKOUT EXACT_SHA FRESH_OUTPUT."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


repo, commit, target = sys.argv[1:]
os.chdir(repo)
out = Path(target).resolve()
out.mkdir(exist_ok=False)
env = dict(os.environ, CARGO_BUILD_JOBS="1", CARGO_TARGET_DIR=str(out / "target"))


def run(*argv):
    return subprocess.check_output(argv, env=env)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cli(*args):
    return run(sys.executable, "tools/service_policy.py", *args)


def check(condition, detail):
    if not condition:
        raise ValueError(detail)


def boot(label, blob, revision, allow):
    uart = out / (label + ".uart")
    cmd = ["qemu-system-aarch64", "-machine", "virt,gic-version=2", "-cpu", "cortex-a72",
           "-smp", "1", "-accel", "tcg", "-m", "128M", "-nodefaults", "-display", "none",
           "-monitor", "none", "-no-reboot", "-serial", "file:" + str(uart), "-kernel", kernel]
    if blob:
        cmd.extend(["-fw_cfg", "name=opt/org.jnox/ipc-policy,file=" + str(blob).replace(",", ",,")])
    rows = ["JNOX IPC POLICY denied"] if revision is None else [
        "JNOX IPC POLICY accepted", f"JNOX IPC POLICY generation={revision}"]
    rows.append("POLICY echo ready")
    for slot, client in enumerate(("alpha", "beta")):
        rows += [f"POLICY {client} peer EACCES", f"POLICY {client} echo " +
                 ("REPLY" if slot in allow else "EACCES")]
        if slot in allow:
            rows.append(f"POLICY echo received {client}")

    def records():
        data = uart.read_bytes() if uart.exists() else b""
        return [s for s in data.rpartition(b"\n")[0].decode(errors="replace").splitlines()
                if s.startswith(("POLICY ", "JNOX IPC POLICY "))]

    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 35
        while sorted(records()) != sorted(rows):
            check(p.poll() is None and time.monotonic() < deadline, (label, records(), rows))
            time.sleep(0.05)
        time.sleep(0.2)
    finally:
        if p.poll() is None:
            p.kill()
        p.wait()
    observed = records()
    check(sorted(observed) == sorted(rows) and observed[0] == rows[0], label)
    for slot in allow:
        client = ("alpha", "beta")[slot]
        check(observed.index(f"POLICY echo received {client}") <
              observed.index(f"POLICY {client} echo REPLY"), label)
    check(frozen == {p: digest(p) for p in frozen}, "package drift")
    print(label, revision, allow, flush=True)
    return dict(case=label, accepted=revision, allowed_slots=allow, uart_sha256=digest(uart),
                artifact_sha256=digest(blob) if blob else None, decisions=observed)


head = run("git", "rev-parse", "HEAD").decode().strip()
check(head == commit and not run("git", "status", "--porcelain", "--untracked-files=no"), "source mismatch")
names = ["North_7", "Dune-4", "Gate9"]
apps = []
public = out / "public.raw"
package = out / "package"
with tempfile.TemporaryDirectory() as temp:
    keys = [Path(temp) / s for s in ("authority", "other")]
    for k in keys:
        run("openssl", "genpkey", "-algorithm", "ED25519", "-out", k)
    cli("export-public", "--private-key", keys[0], "--out", public)
    for feature in ("alpha", "beta", "echo"):
        elf = out / (feature + ".elf")
        run("sh", "sdk/native-aarch64/build-rust.sh", "--features", feature,
            "examples/native-deploy-policy/Cargo.toml", elf)
        apps.append(elf)
    run(sys.executable, "tools/build_native_el0.py", "--board", "virt", "--policy", "fifo",
        "--elf", apps[0], "--priority", "8", "--peer-elf", apps[1], "--peer-priority", "7",
        "--peer-elf", apps[2], "--peer-priority", "6", "--ipc-route", "0:2", "--ipc-route", "1:2",
        "--console-write", "0", "--console-write", "1", "--console-write", "2",
        "--policy-app-name", names[0], "--policy-app-name", names[1], "--policy-app-name", names[2],
        "--policy-pubkey", public, "--policy-generation-floor", "17", "--out", package)
    kernel = package / "kernel.elf"
    identities = package / "policy-identities.json"
    metadata = json.loads((package / "manifest.json").read_bytes())
    packaged = [package / slot["elf"] for slot in metadata["slots"]]
    check([digest(p) for p in apps] == [digest(p) for p in packaged], "ELF mismatch")
    frozen = {p: digest(p) for p in [kernel, identities, public, *apps, *packaged]}
    tests = []
    for label, revision, grants, keynum in [
        ("right-first", 29, [1], 0), ("floor-boundary", 17, [0], 0),
        ("untrusted", 31, [0, 1], 1), ("below", 16, [0, 1], 0),
        ("signed-empty", 35, [], 0), ("recovery", 41, [0, 1], 0)]:
        source = out / (label + ".txt")
        source.write_text(f"version 1\ngeneration {revision}\n" + "".join(
            f"allow {names[i]} {names[2]} call\n" for i in grants))
        blob = out / (label + ".bin")
        cli("compile", source, "--manifest", identities, "--private-key", keys[keynum], "--out", blob)
        active = keynum == 0 and revision >= 17
        tests.append((label, blob, revision if active else None, grants if active else []))
    raw = bytearray(tests[-1][1].read_bytes())
    check(len(raw) == 128, "fixture size")
    raw[24] ^= 1
    body = out / "different-identity.body"
    body.write_bytes(raw[:64])
    raw[64:] = run("openssl", "pkeyutl", "-sign", "-rawin", "-inkey", keys[0], "-in", body)
    wrong = out / "different-identity.bin"
    wrong.write_bytes(raw)
    tests[-1:-1] = [("different-identity", wrong, None, []), ("absent", None, None, [])]

result = dict(source=head, tree=run("git", "rev-parse", "HEAD^{tree}").decode().strip(),
              qemu=run("qemu-system-aarch64", "--version").decode().splitlines()[0], floor=17,
              runner_sha256=digest(Path(__file__).resolve()), public_key_sha256=digest(public),
              kernel_sha256=digest(kernel), apps={name: digest(p) for name, p in zip(names, apps)},
              identities_sha256=digest(identities), boots=[])
for test in tests:
    result["boots"].append(boot(*test))
    (out / "evidence.json").write_text(json.dumps(result, indent=2) + "\n")

