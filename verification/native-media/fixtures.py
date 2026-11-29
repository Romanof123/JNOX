"""Create disposable filesystem images using the host's standard filesystem tools."""
import hashlib
from importlib.metadata import version
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


DOS_FORMATS = ("fat12", "fat16")
FAT_FORMATS = (*DOS_FORMATS, "fat32")
FORMATS = ("fat32", "exfat", "ext4", *DOS_FORMATS)
IMAGE_BYTES = 64 * 1024 * 1024


def run(*args, **kwargs):
    subprocess.run([str(arg) for arg in args], check=True, **kwargs)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as source:
        for data in iter(lambda: source.read(1024 * 1024), b""):
            h.update(data)
    return h.hexdigest()


def dos_mapping(image, fmt):
    """Derive the data area from the BPB and the file's allocation from mtools."""
    with image.open("rb") as disk:
        boot = disk.read(512)
    def word(offset, size=2):
        return int.from_bytes(boot[offset:offset + size], "little")
    sector, cluster, reserved, fats = word(11), word(13, 1), word(14), word(16, 1)
    entries, fat_sectors = word(17), word(22)
    if sector != 512 or cluster != 1 or not entries or not fat_sectors:
        raise ValueError("unexpected sector, cluster or fixed root geometry")
    total = word(19) or word(32, 4)
    if total * sector != image.stat().st_size:
        raise ValueError("BPB sector count differs from the private volume size")
    data_lba = reserved + fats * fat_sectors + (entries * 32 + sector - 1) // sector
    count = (total - data_lba) // cluster
    if not (1 <= count < 4085 if fmt == "fat12" else 4085 <= count < 65525):
        raise ValueError(f"{fmt}: unexpected data cluster count {count}")
    allocation = subprocess.check_output(["mshowfat", "-i", str(image), "::DOCS/HELLO.BIN"], text=True).strip()
    chain = []
    for start, end in re.findall(r"<(\d+)(?:-(\d+))?>", allocation):
        chain.extend(range(int(start), int(end or start) + 1))
    if len(chain) < 2 or len(set(chain)) != len(chain) or any(n < 2 or n >= count + 2 for n in chain):
        raise ValueError(f"invalid mshowfat cluster list: {allocation}")
    receipt = {"data_start_lba": data_lba, "data_clusters": count, "root_entries": entries,
               "mshowfat": allocation, "file_sector_lbas": [data_lba + (c - 2) * cluster for c in chain[:2]]}
    if fmt == "fat12":
        # The packed odd entry begins in byte 511 and ends in byte 512.
        if 341 not in chain[:-1]:
            raise ValueError(f"missing live FAT12 cluster 341 link: {allocation}")
        successor = chain[chain.index(341) + 1]
        with image.open("rb") as disk:
            for mirror in range(fats):
                disk.seek((reserved + mirror * fat_sectors) * sector + 511)
                entry = disk.read(2)
                if len(entry) != 2 or int.from_bytes(entry, "little") >> 4 != successor:
                    raise ValueError("packed FAT12 entry disagrees with mshowfat")
        receipt["packed_link_cluster"] = 341
        receipt["packed_link_byte_offset"] = 511
        receipt["packed_link_successor"] = successor
    return receipt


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
        target.truncate({"fat12": 1440 * 1024, "fat16": 16 * 1024 * 1024}.get(fmt, IMAGE_BYTES))
    nested = Path("DOCS") / "HELLO.BIN"
    output = out / "host-readback.bin"
    empty = out / "host-empty.bin"
    root_file = out / "host-root.bin"
    extra = {}
    if fmt in FAT_FORMATS:
        run("mkfs.fat", "-F", fmt[3:], "-s", "1", image)
        run("mmd", "-i", image, "::DOCS")
        if fmt == "fat12":
            # DOCS consumes cluster 2. Temporarily occupy clusters 3..340.
            pad = out / "allocation-pad.bin"
            with pad.open("xb") as filler:
                filler.truncate(338 * 512)
            run("mcopy", "-i", image, pad, "::PAD.TMP")
        run("mcopy", "-i", image, source / nested, "::DOCS/HELLO.BIN")
        run("mcopy", "-i", image, source / "ROOT.BIN", "::ROOT.BIN")
        run("mcopy", "-i", image, source / "EMPTY.BIN", "::EMPTY.BIN")
        tools = [f"mkfs.fat -F {fmt[3:]} -s 1", "mmd", "mcopy"]
        if fmt == "fat12":
            run("mdel", "-i", image, "::PAD.TMP")
            tools.append("mdel")
        if fmt in DOS_FORMATS:
            run("mattrib", "-i", image, "+r", "::ROOT.BIN")
            extra["dos_geometry"] = dos_mapping(image, fmt)
            tools.extend(["mattrib +r ::ROOT.BIN", "mshowfat"])
        run("fsck.fat", "-n", image)
        run("mcopy", "-i", image, "::DOCS/HELLO.BIN", output)
        run("mcopy", "-i", image, "::ROOT.BIN", root_file)
        run("mcopy", "-i", image, "::EMPTY.BIN", empty)
        tools.extend(["fsck.fat -n", "mcopy"])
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
                   "host_empty_bytes": empty.stat().st_size, **extra}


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
            dst.seek(510 if fmt in FAT_FORMATS else 1024 + 56)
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
