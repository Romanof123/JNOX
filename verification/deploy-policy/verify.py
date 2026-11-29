"""Build one native package, replace its external policy, and check EL0 IPC on cold boots."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools/service_policy.py"
APPS = ("alpha", "beta", "echo")
CLIENTS = APPS[:2]
FW_NAME = "opt/org.jnox/ipc-policy"
FLOOR = 2


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def run(*args, env=None):
    return subprocess.check_output(args, cwd=ROOT, text=True, env=env)


def tool(*args):
    return run(sys.executable, TOOL, *args)


def build(out, public, *, audit=False):
    env = dict(os.environ, CARGO_BUILD_JOBS="1", CARGO_TARGET_DIR=str(out / "cargo"))
    inputs = {name: out / (name + ".elf") for name in APPS}
    for name, elf in inputs.items():
        features = f"{name},audit" if audit else name
        run("sh", "sdk/native-aarch64/build-rust.sh", "--features", features,
            "examples/native-deploy-policy/Cargo.toml", elf, env=env)
    base = [sys.executable, "tools/build_native_el0.py", "--board", "virt", "--policy", "fifo",
            "--elf", inputs["alpha"], "--priority", "8", "--peer-elf", inputs["beta"],
            "--peer-priority", "7", "--peer-elf", inputs["echo"], "--peer-priority", "6",
            "--ipc-route", "0:2", "--ipc-route", "1:2", "--console-write", "0",
            "--console-write", "1", "--console-write", "2"]
    package = out / "package"
    observer = ["--policy-audit", "1"] if audit else []
    run(*base, *observer, "--policy-app-name", "alpha", "--policy-app-name", "beta", "--policy-app-name", "echo",
        "--policy-pubkey", public, "--policy-generation-floor", str(FLOOR), "--out", package, env=env)
    meta = json.loads((package / "manifest.json").read_text())
    manifest = package / "policy-identities.json"
    identity = json.loads(manifest.read_text())
    policy_meta = meta["external_ipc_policy"]
    if (identity["ipc_ceiling"] != [[0, 2], [1, 2]] or len(meta["slots"]) != 3 or
            policy_meta["generation_floor"] != FLOOR or policy_meta["public_key_sha256"] != digest(public)
            or policy_meta["fw_cfg_file"] != FW_NAME):
        raise ValueError("immutable IPC ceiling or process count disagrees with the test")
    kernel = package / "kernel.elf"
    frozen = {kernel: meta["kernel_elf_sha256"], manifest: digest(manifest), public: digest(public)}
    app_hashes = {}
    for slot, name in enumerate(APPS):
        entry = meta["slots"][slot]
        app_hash = digest(inputs[name])
        if (entry["elf_sha256"] != app_hash or
                identity["apps"][slot] != {"name": name, "slot": slot, "elf_sha256": app_hash}):
            raise ValueError(f"manifest and packaged ELF disagree for {name}")
        frozen[package / entry["elf"]] = app_hash
        frozen[inputs[name]] = app_hash
        app_hashes[name] = app_hash
    if len(set(app_hashes.values())) != 3:
        raise ValueError("expected three distinguishable EL0 binaries")
    verify_frozen(frozen)
    if audit:
        if identity.get("audit_reader_slot") != 1 or identity["schema"] != 2:
            raise ValueError("expected the operator grant on beta")
        return kernel, None, manifest, frozen, app_hashes
    legacy = out / "legacy-package"
    run(*base, "--out", legacy, env=env)
    legacy_meta = json.loads((legacy / "manifest.json").read_text())
    if ("external_ipc_policy" in legacy_meta or
            [s["elf_sha256"] for s in legacy_meta["slots"]] != [app_hashes[name] for name in APPS]):
        raise ValueError("static-package control has a different application set or opted into external policy")
    for name, entry in zip(APPS, legacy_meta["slots"], strict=True):
        frozen[legacy / entry["elf"]] = app_hashes[name]
    legacy_kernel = legacy / "kernel.elf"
    frozen[legacy_kernel] = legacy_meta["kernel_elf_sha256"]
    verify_frozen(frozen)
    return kernel, legacy_kernel, manifest, frozen, app_hashes


def verify_frozen(frozen):
    for path, expected in frozen.items():
        if digest(path) != expected:
            raise ValueError(f"immutable input changed: {path.name}")


def compile_policy(out, label, key, manifest, generation, grants, example=None):
    source = out / f"{label}.txt"
    if example is None:
        text = f"version 1\ngeneration {generation}\n" + "".join(f"allow {name} echo call\n" for name in grants)
    else:
        lines = (ROOT / "examples/deploy-policy" / example).read_text(encoding="ascii").splitlines()
        pos, = (i for i, line in enumerate(lines) if line.startswith("generation "))
        lines[pos] = f"generation {generation}"
        text = "\n".join(lines) + "\n"
    source.write_text(text, encoding="ascii")
    dest = out / f"{label}.bin"
    tool("compile", source, "--manifest", manifest, "--private-key", key, "--out", dest)
    return dest


def altered(out, template, case, offset, signer=None):
    """Make exactly one invalid field in a fixture. Sign semantic controls with the trusted key."""
    buf = bytearray(template.read_bytes())
    if len(buf) != 128:
        raise ValueError("unexpected policy wire size")
    buf[offset] ^= 1
    if signer is not None:
        body = out / (case + ".body")
        body.write_bytes(buf[:64])
        sig = subprocess.check_output(["openssl", "pkeyutl", "-sign", "-rawin", "-inkey", signer,
                                       "-in", body])
        if len(sig) != 64:
            raise ValueError("unexpected Ed25519 signature size")
        buf[64:] = sig
    dest = out / (case + ".bin")
    dest.write_bytes(buf)
    return dest


def cases(out, manifest, key, other_key, public):
    a = compile_policy(out, "alpha-only", key, manifest, 2, ["alpha"], "policy-a.txt")
    b = compile_policy(out, "beta-only", key, manifest, 3, ["beta"], "policy-b.txt")
    for artifact, generation, client in ((a, 2, "alpha"), (b, 3, "beta")):
        inspected = tool("inspect", artifact, "--manifest", manifest, "--public-key", public)
        if inspected.splitlines() != [f"manifest_sha256 {json.loads(manifest.read_text())['manifest_sha256']}",
                                      f"generation {generation}", f"allow {client} echo call"]:
            raise ValueError("named offline inspection disagrees with source")
    diff = tool("diff", a, b, "--manifest", manifest, "--public-key", public)
    if diff.splitlines() != ["generation 2 -> 3", "- allow alpha echo call", "+ allow beta echo call"]:
        raise ValueError("policy replacement differs from intended revocation and grant")
    (out / "policy.diff").write_text(diff, encoding="ascii")
    partial = out / "partial.bin"
    partial.write_bytes(a.read_bytes()[:-1])
    oversize = out / "oversize.bin"
    oversize.write_bytes(a.read_bytes() + b"\0")
    alternate = json.loads(manifest.read_text())
    left, right = alternate["apps"][:2]
    left["elf_sha256"], right["elf_sha256"] = right["elf_sha256"], left["elf_sha256"]
    del alternate["manifest_sha256"]
    alternate["manifest_sha256"] = sha256(json.dumps(alternate, sort_keys=True, separators=(",", ":"))
                                           .encode("ascii")).hexdigest()
    alternate_manifest = out / "alternate-identities.json"
    alternate_manifest.write_text(json.dumps(alternate), encoding="ascii")
    wrong_profile = compile_policy(out, "wrong-profile", key, alternate_manifest, 2, ["alpha"])
    return [
        ("alpha-only", a, 2, ["alpha"]),
        ("beta-only", b, 3, ["beta"]),
        ("both", compile_policy(out, "both", key, manifest, 4, CLIENTS), 4, list(CLIENTS)),
        ("deny-all", compile_policy(out, "deny-all", key, manifest, 5, []), 5, []),
        ("absent", None, None, []),
        ("partial", partial, None, []),
        ("oversize", oversize, None, []),
        ("damaged-signature", altered(out, a, "damaged-signature", 127), None, []),
        ("untrusted-signer", compile_policy(out, "untrusted", other_key, manifest, 2, ["alpha"]), None, []),
        ("wrong-profile", wrong_profile, None, []),
        ("unknown-version", altered(out, a, "unknown-version", 8, key), None, []),
        ("over-ceiling", altered(out, a, "over-ceiling", 56, key), None, []),
        ("below-floor", compile_policy(out, "below-floor", key, manifest, 1, ["alpha"]), None, []),
    ]


def expected_records(generation, grants, legacy):
    records = []
    if not legacy:
        if generation is None:
            records.append("JNOX IPC POLICY denied")
        else:
            records.extend(["JNOX IPC POLICY accepted", f"JNOX IPC POLICY generation={generation}"])
    records.append("POLICY echo ready")
    for name in CLIENTS:
        records.extend([f"POLICY {name} peer EACCES",
                        f"POLICY {name} echo " + ("REPLY" if name in grants else "EACCES")])
        if name in grants:
            records.append(f"POLICY echo received {name}")
    return records


def policy_rows(uart):
    data = uart.read_bytes() if uart.exists() else b""
    lines = data.rpartition(b"\n")[0].decode("ascii", errors="replace").splitlines()
    for line in lines:
        if line.startswith(("NATIVE EL0 FAULT", "NATIVE EL0 FAIL", "JNOX PANIC")):
            raise ValueError(f"guest fault: {line}")
        if line.startswith("NATIVE EL0 EXIT PID ") and line not in ("NATIVE EL0 EXIT PID 0 0",
                                                                     "NATIVE EL0 EXIT PID 1 0"):
            raise ValueError(f"unexpected process exit: {line}")
    return [line for line in lines if line.startswith(("POLICY ", "JNOX IPC POLICY "))]


def boot(qemu, kernel, frozen, installed, out, case, artifact, generation, grants, timeout,
         legacy=False, observations=None):
    verify_frozen(frozen)
    out.mkdir()
    if artifact is not None:
        stage = installed.with_suffix(".new")
        shutil.copyfile(artifact, stage)
        stage.replace(installed)
        if digest(artifact) != digest(installed):
            raise ValueError("staged policy differs from source")
    else:
        installed.unlink(missing_ok=True)
    uart = out / "uart.bin"
    cmd = [qemu, "-machine", "virt,gic-version=2", "-cpu", "cortex-a72", "-smp", "1", "-accel", "tcg",
           "-m", "128M", "-nodefaults", "-display", "none", "-monitor", "none", "-no-reboot",
           "-serial", "file:" + str(uart), "-kernel", kernel]
    if artifact is not None:
        cmd.extend(["-fw_cfg", f"name={FW_NAME},file=" + str(installed).replace(",", ",,")])
    expected = Counter(expected_records(generation, grants, legacy) if observations is None else observations)
    with (out / "qemu.stderr").open("wb") as stderr:
        proc = subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=stderr)
        try:
            limit = time.monotonic() + timeout
            while True:
                rows = policy_rows(uart)
                actual = Counter(rows)
                if actual - expected:
                    raise ValueError(f"{case}: unexpected guest records {dict(actual - expected)}")
                if actual == expected:
                    break
                if proc.poll() is not None or time.monotonic() >= limit:
                    raise ValueError(f"{case}: missing guest records {dict(expected - actual)} (see {out})")
                time.sleep(0.02)
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
    ordered = policy_rows(uart)
    if Counter(ordered) != expected:
        raise ValueError(f"{case}: guest records changed before VM stop")
    first_probe = next(i for i, row in enumerate(ordered) if row.startswith("POLICY "))
    if any(row.startswith("JNOX IPC POLICY ") for row in ordered[first_probe:]):
        raise ValueError("launch records appeared before the boot policy decision")
    for name in grants:
        if ordered.index(f"POLICY echo received {name}") > ordered.index(f"POLICY {name} echo REPLY"):
            raise ValueError("client returned before the service received its request")
    verify_frozen(frozen)
    return dict(case=case, kernel_sha256=digest(kernel),
                installed_sha256=digest(installed) if installed.exists() else None,
                active_generation=generation, uart_sha256=digest(uart), guest_records=ordered)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path, help="fresh local output directory")
    p.add_argument("--timeout", type=float, default=25, help="wall seconds per cold boot")
    args = p.parse_args()
    if not 1 <= args.timeout <= 300:
        p.error("--timeout must be in 1..300 seconds")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    qemu = shutil.which("qemu-system-aarch64")
    if not qemu:
        p.error("requires qemu-system-aarch64")
    with tempfile.TemporaryDirectory(prefix="jnox-policy-signers-") as temporary:
        key, other_key = (Path(temporary) / name for name in ("trusted.pem", "other.pem"))
        for path in (key, other_key):
            run("openssl", "genpkey", "-algorithm", "ED25519", "-out", path)
        public = out / "public.raw"
        tool("export-public", "--private-key", key, "--out", public)
        kernel, legacy_kernel, manifest, frozen, apps = build(out, public)
        fixtures = cases(out, manifest, key, other_key, public)
    boots = []
    for case, artifact, generation, grants in fixtures:
        receipt = boot(qemu, kernel, frozen, out / "installed.policy", out / case,
                       case, artifact, generation, grants, args.timeout)
        boots.append(receipt)
        print(f"PASS {case}", flush=True)
    control = boot(qemu, legacy_kernel, frozen, out / "installed.policy", out / "static-control",
                   "static-control", None, None, CLIENTS, args.timeout, legacy=True)
    result = {"source": run("git", "rev-parse", "HEAD").strip(), "qemu": run(qemu, "--version").splitlines()[0],
              "floor": FLOOR, "public_key_sha256": digest(public), "app_elf_sha256": apps,
              "identity_manifest": json.loads(manifest.read_text()),
              "kernel_sha256": digest(kernel), "boots": boots, "legacy_static_control": control}
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"{len(boots)} cold boots passed using one package; legacy static control passed")


if __name__ == "__main__":
    main()
