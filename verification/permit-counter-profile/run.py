"""Build the pinned native #401 roles and capture one cold QEMU 6.2 clock-profile boot."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time

SOURCE = "7c9a0d75a9d5a55d9402f1017a762793529e4212"
ROLES = ("sender", "receiver", "supervisor")


def sha(path):
    with Path(path).open("rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
        return digest.hexdigest()


def save(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n")


def run_build(cmd, source, log, env):
    with log.open("wb") as stream:
        subprocess.run(cmd, cwd=source, env=env, check=True, stdout=stream, stderr=subprocess.STDOUT)


def package(args, env):
    cache = args.packages
    cache.mkdir(parents=True, exist_ok=True)
    roles = cache / "apps"
    quantum = args.hz // 100 if args.policy == "rr" else None
    pkg = cache / f"{args.policy}-{args.case}-{args.hz if quantum else 'shared'}"
    with (cache / "package.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not roles.exists():
            with tempfile.TemporaryDirectory(dir=cache) as temp:
                stage = Path(temp) / "apps"
                stage.mkdir()
                app_env = dict(env, CARGO_TARGET_DIR=str(Path(temp) / "target"))
                builds = []
                for role in ROLES:
                    cmd = ["sh", "sdk/native-aarch64/build-rust.sh",
                           f"examples/native-safety-channel/{role}/Cargo.toml", str(stage / f"{role}.elf")]
                    builds.append(cmd)
                    run_build(cmd, args.source, args.out / f"{role}.build.log", app_env)
                save(stage / "identities.json", dict(source=SOURCE, argv=builds,
                     sha256={r: sha(stage / f"{r}.elf") for r in ROLES}))
                stage.rename(roles)
        identities = {r: sha(roles / f"{r}.elf") for r in ROLES}
        built = json.loads((roles / "identities.json").read_bytes())
        if built["source"] != SOURCE or built["sha256"] != identities:
            raise ValueError("cached application identities disagree with the source or ELF files")
        if not pkg.exists():
            with tempfile.TemporaryDirectory(dir=cache) as temp:
                stage = Path(temp) / "package"
                cmd = [sys.executable, "tools/build_native_el0.py", "--out", str(stage),
                       "--board", "virt", "--policy", args.policy, "--elf", str(roles / "sender.elf"),
                       "--peer-elf", str(roles / "receiver.elf"), "--peer-elf", str(roles / "supervisor.elf"),
                       "--arg", args.case, "--peer-arg", args.case, "--peer2-arg", args.case,
                       "--priority", "7", "--peer-priority", "6", "--peer-priority", "4",
                       "--ipc-route", "2:0", "--ipc-route", "2:1", "--loan-route", "0:1",
                       "--safety-channel", "--safety-boundary"]
                if quantum:
                    cmd += ["--quantum-ticks", str(quantum)]
                run_build(cmd, args.source, args.out / "kernel.build.log", env)
                stage.rename(pkg)
    m = json.loads((pkg / "manifest.json").read_bytes())
    if (m["commit"] != SOURCE or m["tracked_changes"] or m["policy"] != args.policy
        or (m["board"], m["profile"], m["app"]) != ("virt", "native", "process")
        or m["safety_boundary"]["scenario"] != args.case or m["quantum_ticks"] != quantum
        or [m["safety_channel"][r] for r in ("producer", "controller", "supervisor")] != [0, 1, 2]
        or m["ipc_routes"] != [{"caller": 2, "server": 0}, {"caller": 2, "server": 1}]
        or m["loan_route"] != {"producer": 0, "consumer": 1} or len(m["slots"]) != 3
        or [(s["slot"], s["priority"]) for s in m["slots"]] != [(0, 7), (1, 6), (2, 4)]
        or sha(pkg / "kernel.elf") != m["kernel_elf_sha256"]):
        raise ValueError("cached package does not match the requested profile")
    for role, slot in zip(ROLES, m["slots"]):
        if (slot["argv"] != ["/bin/app", args.case] or
                identities[role] != slot["elf_sha256"] or sha(pkg / slot["elf"]) != identities[role]):
            raise ValueError(f"cached package has mismatched {role} executable or arguments")
    shutil.copyfile(pkg / "kernel.elf", args.out / "kernel.elf")
    shutil.copyfile(pkg / "manifest.json", args.out / "manifest.json")
    return pkg, identities


def capture(args, pkg, identities, tree):
    out = args.out
    kernel = out / "kernel.elf"
    sys.path.insert(0, str(args.source / "tools"))
    from qemu_capture import request
    from native_el0_capture import symbol_address

    nm = subprocess.check_output(["aarch64-linux-gnu-nm", "-nS", kernel], text=True)
    base = symbol_address(nm, "_start")
    size = symbol_address(nm, "__stack_top") - base
    enable = symbol_address(nm, "jnox_virtual_permit_enable")
    if base != 0x40200000 or not 0 < size <= 48 << 20 or not base <= enable <= base + size - 8:
        raise ValueError("linked kernel capture aperture or device register outside bounds")
    qemu = Path(shutil.which("qemu-system-aarch64") or "").resolve(strict=True)
    version = subprocess.check_output([qemu, "--version"], text=True)
    if not re.search(r"QEMU emulator version 6\.2\.", version):
        raise ValueError(f"requires QEMU 6.2: {version}")
    with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="jnox401-") as temp:
        scratch = Path(temp)
        uart, sock = scratch / "uart.bin", scratch / "qmp.sock"
        argv = [str(qemu), "-machine", "virt-6.2,gic-version=2", "-cpu", f"cortex-a72,cntfrq={args.hz}",
                "-smp", "1", "-accel", "tcg,thread=single", "-m", "128M", "-nodefaults", "-display",
                "none", "-monitor", "none", "-no-reboot", "-serial", f"file:{uart}",
                "-qmp", f"unix:{sock},server=on,wait=off", "-kernel", str(kernel)]
        if args.clock == "count0":
            argv += ["-icount", "shift=0,align=off,sleep=off"]
        save(out / "launch.json", dict(source_revision=SOURCE, source_tree=tree, runner_sha256=sha(__file__),
             qemu_path=str(qemu), qemu_version=version, qemu_sha256=sha(qemu), argv=argv, case=args.case,
             clock=args.clock, policy=args.policy, requested_hz=args.hz, kernel_elf=str(kernel),
             kernel_sha256=sha(kernel), role_sha256=identities, package=str(pkg),
             ram_base=base, ram_bytes=size, enable_address=enable))
        marker = "starting"
        exits = {}
        with (out / "qemu.stderr").open("wb") as log:
            proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
            try:
                deadline = time.monotonic() + 55
                while not sock.exists() and proc.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                with socket.socket(socket.AF_UNIX) as conn:
                    conn.settimeout(15)
                    conn.connect(str(sock))
                    with conn.makefile("rwb", buffering=0) as qmp:
                        if "QMP" not in json.loads(qmp.readline()):
                            raise ValueError("missing QMP greeting")
                        request(qmp, "qmp_capabilities")
                        while time.monotonic() < deadline and proc.poll() is None:
                            raw = uart.read_bytes() if uart.exists() else b""
                            exits = {int(p): int(v) for p, v in re.findall(
                                rb"(?m)^NATIVE EL0 EXIT PID (\d+) (-?\d+)\r?$", raw)}
                            if set(exits) == {0, 1, 2}:
                                marker = "EXIT"
                                break
                            if b"NATIVE EL0 FAULT " in raw or len(raw) > 8 << 20:
                                marker = "FAULT_OR_UART_LIMIT"
                                break
                            time.sleep(0.02)
                        else:
                            marker = "TIMEOUT_OR_QEMU_EXIT"
                        request(qmp, "pmemsave", val=enable, size=8, filename=str(scratch / "enable.bin"))
                        request(qmp, "stop")
                        request(qmp, "pmemsave", val=base, size=size, filename=str(scratch / "ram.bin"))
                        request(qmp, "quit")
                proc.wait(timeout=5)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                for name in ("uart.bin", "enable.bin", "ram.bin"):
                    if (scratch / name).is_file():
                        shutil.copyfile(scratch / name, out / name)
                raw = (out / "uart.bin").read_bytes() if (out / "uart.bin").exists() else b""
                hz = [int(n) for n in re.findall(rb"(?m)^NATIVE SAFETY EVENT 1 \d+ (\d+) ", raw)]
                files = {p.name: sha(p) for p in out.iterdir() if p.is_file()}
                save(out / "session.json", dict(marker=marker, observed_slot_exits=exits,
                     guest_hz=hz[0] if len(hz) == 1 else None, qemu_returncode=proc.returncode,
                     hashes=files))
        if (marker != "EXIT" or exits != {0: 71, 1: 72, 2: 73} or hz != [args.hz]
                or (out / "ram.bin").stat().st_size != size or (out / "enable.bin").stat().st_size != 8
                or proc.returncode != 0):
            raise ValueError(f"incomplete capture: {marker}, exits={exits}, guest frequencies={hz}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help=f"clean guest checkout at {SOURCE}")
    parser.add_argument("--packages", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path, help="new directory for this cold boot")
    parser.add_argument("--policy", required=True, choices=("fifo", "rr"))
    parser.add_argument("--hz", required=True, type=int)
    parser.add_argument("--case", choices=("arrival-before", "arrival-same", "arrival-after"),
                        default="arrival-same")
    parser.add_argument("--clock", choices=("count0", "default"), default="count0")
    args = parser.parse_args()
    if args.hz <= 0 or args.hz % 1000 or 1_000_000_000 % args.hz:
        parser.error("frequency must represent integer milliseconds and divide 1 GHz exactly")
    args.source, args.packages, args.out = (p.resolve() for p in (args.source, args.packages, args.out))
    def git(*cmd):
        return subprocess.check_output(["git", *cmd], cwd=args.source, text=True).strip()
    if git("rev-parse", "HEAD") != SOURCE or git("status", "--porcelain", "--untracked-files=no"):
        parser.error(f"guest source requires a clean tracked tree at {SOURCE}")
    args.out.mkdir(parents=True, exist_ok=False)
    tree = git("rev-parse", "HEAD^{tree}")
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", CARGO_BUILD_JOBS="1")
    pkg, identities = package(args, env)
    capture(args, pkg, identities, tree)
    print(args.out, flush=True)


if __name__ == "__main__":
    main()
