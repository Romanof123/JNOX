#!/usr/bin/env python3
"""Prepare, boot or replay the #501 serial-only AArch64 Linux baseline."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import secrets
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
RELEASE = "6.18.65-0-virt"
KERNEL_APK = "linux-virt-6.18.65-r0.apk"
BUSYBOX_APK = "busybox-static-1.37.0-r30.apk"
APK_PINS = {
    KERNEL_APK: "859ad147c29bf3c6d84a3ff84280aa5c94d890dc37ada31b072d099a8437f8e0",
    BUSYBOX_APK: "44c9abdfb970f398fa72c8382fe2d8808eea16beaf82daf6ac708b92f1b8659e",
}
FILE_PINS = {
    "Image": "4eb5c87867473f20f5ce5084c23f3dff587c84327f3fbba0cfe3157133c20c29",
    "config": "72f421144719596a38b40adb2eec8ded2628827518438d23d5b3f0f97cee02ed",
    "busybox.static": "198f6f675a49ac734082e054b823d3e2e947180ca2f632852ae1c09e950fd676",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def save(path, obj):
    path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def apk_members(path, names):
    raw = path.read_bytes()
    require(sha(raw) == APK_PINS[path.name], f"APK digest mismatch: {path.name}")
    members = {}
    with gzip.open(io.BytesIO(raw)) as stream, tarfile.open(fileobj=stream, mode="r|", ignore_zeros=True) as apk:
        for entry in apk:
            if entry.name in names:
                require(entry.isfile() and entry.name not in members, "unexpected APK entry")
                members[entry.name] = apk.extractfile(entry).read()
                if len(members) == len(names):
                    break
    require(set(members) == set(names), "missing APK payload")
    return members


def initramfs(busybox, init):
    # Fixed newc metadata and zero padding, following the #416 archive writer.
    buf = bytearray()

    def entry(name, mode, data=b"", rmajor=0, rminor=0):
        name = name.encode("ascii") + b"\0"
        fields = (len(buf) + 1, mode, 0, 0, 1, 0, len(data), 0, 0, rmajor, rminor, len(name), 0)
        buf.extend(b"070701" + "".join(f"{n:08x}" for n in fields).encode("ascii") + name)
        buf.extend(b"\0" * (-len(buf) % 4))
        buf.extend(data)
        buf.extend(b"\0" * (-len(buf) % 4))

    for name in ("bin", "dev", "proc"):
        entry(name, stat.S_IFDIR | 0o755)
    entry("dev/console", stat.S_IFCHR | 0o600, rmajor=5, rminor=1)
    entry("bin/sh", stat.S_IFLNK | 0o777, b"busybox")
    entry("bin/busybox", stat.S_IFREG | 0o755, busybox)
    entry("init", stat.S_IFREG | 0o755, init)
    entry("TRAILER!!!", 0)
    return bytes(buf)


def init_source():
    return (HERE / "init").read_text(encoding="ascii").encode("ascii")


def observer_sha():
    return sha(Path(__file__).read_text(encoding="utf-8").encode("utf-8"))


def operands(directory):
    hashes = {name: sha((directory / name).read_bytes()) for name in FILE_PINS}
    require(hashes == FILE_PINS, "kernel, config or static userspace digest mismatch")
    init = init_source()
    expected = initramfs((directory / "busybox.static").read_bytes(), init)
    require((directory / "initramfs.cpio").read_bytes() == expected, "initramfs differs from checked inputs")
    hashes["initramfs.cpio"] = sha(expected)
    return {"format": 1, "release": RELEASE, "architecture": "aarch64",
            "apk_sha256": APK_PINS, "files_sha256": hashes, "init_sha256": sha(init)}


def prepare(intake, out):
    require(not out.exists(), "select a new package directory")
    config = "boot/config-" + RELEASE
    kernel = apk_members(intake / KERNEL_APK, [config, "boot/vmlinuz-virt"])
    busybox = apk_members(intake / BUSYBOX_APK, ["bin/busybox.static"])["bin/busybox.static"]
    boot = kernel["boot/vmlinuz-virt"]
    offset, size = struct.unpack_from("<II", boot, 8)
    require(boot[24:28] == b"gzip" and offset + size <= len(boot), "unexpected Alpine EFI zboot header")
    image = gzip.decompress(boot[offset:offset + size])
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".linux-guest-") as temp:
        stage = Path(temp) / "package"
        stage.mkdir()
        for name, data in (("Image", image), ("config", kernel[config]), ("busybox.static", busybox),
                           ("initramfs.cpio", initramfs(busybox, init_source()))):
            (stage / name).write_bytes(data)
        manifest = operands(stage)
        save(stage / "package.json", manifest)
        stage.rename(out)
    print(f"Prepared Linux {RELEASE}, initramfs SHA-256 {manifest['files_sha256']['initramfs.cpio']}")


def command(challenge):
    return ["qemu-system-aarch64", "-machine", "virt,virtualization=off,gic-version=2",
            "-cpu", "cortex-a72", "-accel", "tcg", "-smp", "1", "-m", "192M", "-nodefaults",
            "-display", "none", "-monitor", "none", "-nic", "none", "-serial", "stdio", "-no-reboot",
            "-kernel", "Image", "-initrd", "initramfs.cpio", "-append",
            f"console=ttyAMA0,115200 rdinit=/init nokaslr panic=-1 jnox.challenge={challenge}"]


def observe(serial, challenge):
    require(isinstance(challenge, str) and re.fullmatch("[0-9a-f]{32}", challenge), "invalid host challenge")
    lines = serial.decode("utf-8", errors="replace").splitlines()
    markers = [line for line in lines if line.startswith("JNOX_LINUX_INIT ")]
    expected = ["JNOX_LINUX_INIT pid=1", f"JNOX_LINUX_INIT machine=aarch64 release={RELEASE}",
                f"JNOX_LINUX_INIT command=sha256sum result={sha(challenge.encode('ascii'))}",
                "JNOX_LINUX_INIT action=poweroff"]
    require(markers == expected, "PID 1 serial results differ from the expected sequence")
    require(any(line.endswith("reboot: Power down") for line in lines[lines.index(markers[-1]) + 1:]),
            "missing Linux power-down after PID 1")
    require(not any("Kernel panic" in line or "Oops:" in line for line in lines), "guest kernel fault")
    return markers


def verified_package(package):
    actual = operands(package)
    require(actual == read_json(package / "package.json"), "package receipt mismatch")
    return actual


def direct(package, out, timeout):
    manifest = verified_package(package)
    qemu = shutil.which("qemu-system-aarch64")
    require(qemu, "qemu-system-aarch64 is required")
    challenge = secrets.token_hex(16)
    argv = command(challenge)
    out.mkdir(parents=True, exist_ok=False)
    save(out / "launch.json", {"challenge": challenge, "argv": argv})
    serial = out / "serial.log"
    stderr = out / "qemu.stderr"
    with serial.open("wb") as uart, stderr.open("wb") as errors:
        result = subprocess.run([qemu, *argv[1:]], cwd=package, stdin=subprocess.DEVNULL,
                                stdout=uart, stderr=errors, timeout=timeout)
    require(result.returncode == 0, f"QEMU exited with code {result.returncode}; see {stderr}")
    capture = serial.read_bytes()
    markers = observe(capture, challenge)
    version = subprocess.check_output([qemu, "--version"], text=True).splitlines()[0]
    save(out / "result.json", {"format": 1, "mode": "direct-qemu", "package": manifest,
                               "observer_sha256": observer_sha(),
                               "argv": argv, "challenge": challenge, "returncode": result.returncode,
                               "qemu_version": version, "qemu_sha256": sha(Path(qemu).read_bytes()),
                               "serial_sha256": sha(capture), "stderr_sha256": sha(stderr.read_bytes()),
                               "observed": markers})
    print("\n".join(markers))


def replay(package, run):
    record = read_json(run / "result.json")
    capture = (run / "serial.log").read_bytes()
    challenge = record["challenge"]
    observed = observe(capture, challenge)
    argv = command(challenge)
    require(record["format"] == 1 and record["mode"] == "direct-qemu" and record["returncode"] == 0
            and record["observer_sha256"] == observer_sha()
            and record["package"] == verified_package(package) and record["argv"] == argv
            and read_json(run / "launch.json") == {"challenge": challenge, "argv": argv}
            and record["serial_sha256"] == sha(capture) and record["observed"] == observed
            and record["stderr_sha256"] == sha((run / "qemu.stderr").read_bytes()), "capture receipt mismatch")
    print("Direct Linux boot capture replay passed")


def pair(package, first, second):
    for run in (first, second):
        replay(package, run)
    challenges = [read_json(run / "result.json")["challenge"] for run in (first, second)]
    require(challenges[0] != challenges[1], "both boots used the same challenge")
    for run, stale in zip((first, second), reversed(challenges)):
        try:
            observe((run / "serial.log").read_bytes(), stale)
        except ValueError as error:
            require(str(error) == "PID 1 serial results differ from the expected sequence",
                    "unexpected stale-challenge outcome")
        else:
            raise ValueError("accepted another boot's challenge")
    print("Two direct boots replayed; both stale challenges rejected")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    prep = actions.add_parser("prepare")
    prep.add_argument("--intake", required=True, type=Path, help="directory holding the two original APKs")
    prep.add_argument("--out", required=True, type=Path)
    boot = actions.add_parser("direct")
    boot.add_argument("--package", required=True, type=Path)
    boot.add_argument("--out", required=True, type=Path)
    boot.add_argument("--timeout", default=120, type=int, help="maximum boot time in seconds")
    check = actions.add_parser("replay")
    check.add_argument("--package", required=True, type=Path)
    check.add_argument("--run", required=True, type=Path)
    both = actions.add_parser("pair")
    both.add_argument("--package", required=True, type=Path)
    both.add_argument("--first", required=True, type=Path)
    both.add_argument("--second", required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.action == "prepare":
            prepare(args.intake, args.out)
        elif args.action == "direct":
            require(args.timeout > 0, "use a positive timeout")
            direct(args.package, args.out, args.timeout)
        elif args.action == "replay":
            replay(args.package, args.run)
        else:
            pair(args.package, args.first, args.second)
    except (OSError, ValueError, KeyError, tarfile.TarError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Linux guest {args.action} failed: {error}\n")


if __name__ == "__main__":
    main()
