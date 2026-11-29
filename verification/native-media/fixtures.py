"""Create disposable filesystem images using the host's standard filesystem tools."""
import hashlib
from importlib.metadata import version
import os
from pathlib import Path
import shutil
import subprocess
import sys


FORMATS = ("fat32", "exfat", "ext4")
IMAGE_BYTES = 64 * 1024 * 1024


def run(*args, **kwargs):
    subprocess.run([str(arg) for arg in args], check=True, **kwargs)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as source:
        for data in iter(lambda: source.read(1024 * 1024), b""):
            h.update(data)
    return h.hexdigest()


def exfat_files(image, directory, writable):
    """Use an independent host implementation directly on an unmounted raw file."""
    from FATtools import Volume
    root = Volume.vopen(str(image), "r+b" if writable else "rb", what="volume")
    try:
        docs = root.mkdir("DOCS") if writable else root.opendir("DOCS")
        for table, name, source, output in (
                (docs, "HELLO.BIN", "DOCS/HELLO.BIN", "host-readback.bin"),
                (root, "EMPTY.BIN", "EMPTY.BIN", "host-empty.bin"),
                (root, "ROOT.BIN", "ROOT.BIN", "host-root.bin")):
            handle = table.create(name) if writable else table.open(name)
            if not handle.IsValid:
                raise ValueError(f"external exFAT tool could not open {name}")
            if writable:
                contents = (directory / source).read_bytes()
                if contents:
                    handle.write(bytearray(contents))
            else:
                with (directory / output).open("xb") as out:
                    out.write(handle.read())
            handle.close()
    finally:
        Volume.vclose(root)


def populate(out, fmt, source):
    out.mkdir()
    image = out / (fmt + ".raw")
    with image.open("xb") as target:
        target.truncate(IMAGE_BYTES)
    nested = Path("DOCS") / "HELLO.BIN"
    output = out / "host-readback.bin"
    empty = out / "host-empty.bin"
    root_file = out / "host-root.bin"
    if fmt == "fat32":
        run("mkfs.fat", "-F", "32", "-s", "1", image)
        run("mmd", "-i", image, "::DOCS")
        run("mcopy", "-i", image, source / nested, "::DOCS/HELLO.BIN")
        run("mcopy", "-i", image, source / "ROOT.BIN", "::ROOT.BIN")
        run("mcopy", "-i", image, source / "EMPTY.BIN", "::EMPTY.BIN")
        run("fsck.fat", "-n", image)
        run("mcopy", "-i", image, "::DOCS/HELLO.BIN", output)
        run("mcopy", "-i", image, "::ROOT.BIN", root_file)
        run("mcopy", "-i", image, "::EMPTY.BIN", empty)
        tools = ["mkfs.fat -F 32 -s 1", "mmd", "mcopy", "fsck.fat -n", "mcopy"]
    elif fmt == "exfat":
        run("mkfs.exfat", "-c", "4096", image)
        run(sys.executable, __file__, "populate", image, source)
        run("fsck.exfat", "-n", image)
        run(sys.executable, __file__, "extract", image, out)
        host = "FATtools " + version("FATtools")
        tools = ["mkfs.exfat -c 4096", host + " r+b", "fsck.exfat -n", host + " rb"]
    elif fmt == "ext4":
        run("mke2fs", "-q", "-t", "ext4", "-F", "-b", "4096", "-I", "256",
            "-O", "none,extent,filetype", "-E", "lazy_itable_init=0", "-d", source, image)
        run("e2fsck", "-fn", image)
        # Fixed relative host paths avoid the debugfs command parser interpreting
        # metacharacters in the caller-selected output directory.
        run("debugfs", "-R", "dump /DOCS/HELLO.BIN host-readback.bin", image, cwd=out)
        run("debugfs", "-R", "dump /ROOT.BIN host-root.bin", image, cwd=out)
        run("debugfs", "-R", "dump /EMPTY.BIN host-empty.bin", image, cwd=out)
        tools = ["mke2fs -t ext4 -b 4096 -I 256 -O none,extent,filetype -d", "e2fsck -fn", "debugfs dump"]
    else:
        raise ValueError("unknown media format")
    if (output.read_bytes() != (source / nested).read_bytes() or empty.read_bytes() != b""
            or root_file.read_bytes() != (source / "ROOT.BIN").read_bytes()):
        raise ValueError(f"{fmt}: external reader disagrees with host input")
    return image, {"host_tools": tools, "bytes": image.stat().st_size, "sha256": digest(image),
                   "host_payload_sha256": digest(output), "host_root_sha256": digest(root_file),
                   "host_empty_bytes": empty.stat().st_size}


def corrupt_copy(image, out, fmt):
    """Damage the selected format's mandatory mount metadata in a new private file."""
    with out.open("xb") as dst, image.open("rb") as src:
        shutil.copyfileobj(src, dst, 1024 * 1024)
    with out.open("r+b") as dst:
        if fmt == "exfat":
            for sector in (11, 23):
                dst.seek(512 * sector)
                first = dst.read(1)
                dst.seek(-1, os.SEEK_CUR)
                dst.write(bytes([first[0] ^ 1]))
        else:
            dst.seek(510 if fmt == "fat32" else 1024 + 56)
            dst.write(b"\0\0")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Run external exFAT userspace file operations.")
    parser.add_argument("operation", choices=("populate", "extract"))
    parser.add_argument("image", type=Path)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    if not args.image.is_file() or args.image.is_symlink():
        parser.error("only a private regular image is supported")
    exfat_files(args.image, args.directory, args.operation == "populate")
