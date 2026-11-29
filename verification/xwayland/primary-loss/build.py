"""Relink the explicitly selected primary-loss server in a fresh private build directory."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "resident")]
from primary_loss_receipt import (BASE_ELF, KIND, OS_ARCHIVE, RELEASE, SOURCES, TARGET, digest,
                                  has_fixture_symbol, symbol_rows, validate_fixture)
from runtime_image import layout
from server_receipt import verify

SOURCE_TREE = "xwayland-24.1.6"
BUILD_TREE = "xwayland-build"
OS_OBJECT = "os/liblibxserver_os.a.p/utils.c.o"
WINDOW_OBJECT = "hw/xwayland/Xwayland.p/xwayland-window.c.o"
OS_OBJECT_LIB = "os/liblibxserver_os.a"


def require_hash(path, expected):
    if digest(path) != expected:
        raise ValueError(f"unexpected digest for {path}")


def recorded_command(build, target):
    # This Ninja tool prints a single command without executing any build edges.
    rows = subprocess.check_output(["ninja", "-C", build, "-t", "commands", "-s", target],
                                   text=True).splitlines()
    if len(rows) != 1:
        raise ValueError(f"expected one recorded command for {target}")
    return shlex.split(rows[0])


def check_clang(args, target, source=None):
    if (Path(args[0]).name != "clang" or args.count("-o") != 1 or args[args.index("-o") + 1] != target
            or "--target=aarch64-none-elf" not in args or any(x in (";", "&&", "||", "|", ">") for x in args)):
        raise ValueError(f"unexpected canonical compiler command for {target}")
    if source is not None and (args.count("-c") != 1 or args[args.index("-c") + 1] != f"../{SOURCE_TREE}/{source}"
                               or args.count("-MF") != 1 or args[args.index("-MF") + 1] != target + ".d"):
        raise ValueError(f"unexpected compile source or dependency output for {target}")


def build(base, out, upstream):
    if out.is_relative_to(base.parent) or base.is_relative_to(out):
        raise ValueError("use a fresh output directory outside the canonical server build")
    original_build = base / BUILD_TREE
    require_hash(upstream, RELEASE)
    require_hash(original_build / TARGET, BASE_ELF)
    if ((base / "Xwayland.sha256").read_text().split() != [BASE_ELF, TARGET] or
            has_fixture_symbol(original_build / TARGET)):
        raise ValueError("expected the ordinary verified no-follow server")
    src, work = out / SOURCE_TREE, out / BUILD_TREE
    args = {target: recorded_command(original_build, target) for target in (OS_OBJECT, WINDOW_OBJECT, OS_OBJECT_LIB, TARGET)}
    for obj, unit in zip((OS_OBJECT, WINDOW_OBJECT), SOURCES):
        check_clang(args[obj], obj, unit)
    link = args[TARGET]
    check_clang(link, TARGET)
    archive_paths = [Path(arg) for arg in link if Path(arg).name == "libjnox-wayland-os.a"]
    if (len(archive_paths) != 1 or archive_paths[0] != base.parent / "os-prefix/lib/libjnox-wayland-os.a"
            or link.count(OS_OBJECT_LIB) != 1 or link.count(WINDOW_OBJECT) != 1):
        raise ValueError("unexpected canonical archive selection")
    archive = archive_paths[0]
    require_hash(archive, OS_ARCHIVE)
    ar = args[OS_OBJECT_LIB]
    if (ar[:7] != ["rm", "-f", OS_OBJECT_LIB, "&&", "llvm-ar", "csrDT", OS_OBJECT_LIB]
            or ar.count(OS_OBJECT) != 1 or not all(Path(p).parent.as_posix() == OS_OBJECT_LIB + ".p"
                                                   and p.endswith(".o") for p in ar[7:])):
        raise ValueError("unexpected canonical OS convenience archive command")
    out.mkdir()
    # A real copy gives all private .o, .d, thin archive and ELF outputs new
    # inodes. The original source tree and build graph are never patched or rebuilt.
    shutil.copytree(base / SOURCE_TREE, src)
    shutil.copytree(original_build, work)
    for unit, expected in SOURCES.items():
        require_hash(src / unit, expected)
    subprocess.run(link, cwd=work, check=True)
    require_hash(work / TARGET, BASE_ELF)
    subprocess.run(["patch", "--batch", "--forward", "--fuzz=0", "-p1", "-i", HERE / "fixture.patch"],
                   cwd=src, check=True)
    shutil.copyfile(HERE / "fixture.h", src / "os/jnox-primary-loss.h")
    for obj in (OS_OBJECT, WINDOW_OBJECT):
        subprocess.run(args[obj], cwd=work, check=True)
    (work / OS_OBJECT_LIB).unlink()
    subprocess.run(ar[4:], cwd=work, check=True)
    subprocess.run(link, cwd=work, check=True)
    server_elf = work / TARGET
    output_hash = verify(out, resident=True)
    witnesses = symbol_rows(server_elf)
    if len(witnesses) != 1:
        raise ValueError("expected one linked diagnostic witness")
    require_hash(original_build / TARGET, BASE_ELF)
    require_hash(archive, OS_ARCHIVE)
    record = {"kind": KIND, "release_sha256": RELEASE, "canonical_elf_sha256": BASE_ELF,
              "baseline_relink_sha256": BASE_ELF, "server_elf_sha256": output_hash,
              "os_archive_sha256": OS_ARCHIVE, "os_archive": str(archive), "source_sha256": SOURCES,
              "patch_sha256": digest(HERE / "fixture.patch"), "witness_source_sha256": digest(HERE / "fixture.h"),
              "patched_source_sha256": {unit: digest(src / unit) for unit in SOURCES},
              "diagnostic_objects_sha256": {obj: digest(work / obj) for obj in (OS_OBJECT, WINDOW_OBJECT)},
              "witness_va": int(witnesses[0][2], 16), "server_layout": layout(server_elf.read_bytes()),
              "commands": args}
    receipt = out / "primary-loss.json"
    receipt.write_text(json.dumps(record, indent=2) + "\n")
    validate_fixture(out)
    print(f"{output_hash}  {server_elf}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("canonical", type=Path, help="canonical no-follow server directory containing Xwayland.sha256")
    p.add_argument("out", type=Path, help="fresh private diagnostic server directory")
    p.add_argument("upstream", type=Path, help="pinned xwayland-24.1.6.tar.xz")
    p.add_argument("lock", type=Path, help="shared serial build/guest lock")
    a = p.parse_args()
    os.umask(0o077)
    with a.lock.open("a") as shared:
        fcntl.flock(shared, fcntl.LOCK_EX)
        build(a.canonical.resolve(), a.out.resolve(), a.upstream.resolve())
