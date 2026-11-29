"""Offline provisioner for the JNXSAFE2 multi-file virtual reference volume."""
import argparse
import re
import struct
from pathlib import Path

from image import SECTOR, crc32c, data_sector, set_sector


def seal(sector):
    struct.pack_into("<I", sector, 508, crc32c(sector[:508]))
    return bytes(sector)


def directory(names):
    if not 2 <= len(names) <= 4 or len(set(names)) != len(names):
        raise ValueError("the directory needs two to four distinct names")
    sector = bytearray(SECTOR)
    sector[:8] = b"JNXSAFE2"
    sector[8] = len(names)
    for i, name in enumerate(names):
        if re.fullmatch(rb"[a-zA-Z0-9_-]{1,31}", name) is None:
            raise ValueError("invalid directory basename")
        pos = 16 + i * 32
        sector[pos] = len(name)
        sector[pos + 1:pos + 1 + len(name)] = name
    return seal(sector)


def record(slot, name, generation, payload):
    if not 1 <= generation < 2**64 or not 0 <= slot < 4:
        raise ValueError("invalid generation or slot")
    sector = bytearray(SECTOR)
    struct.pack_into("<8sQIBBBxI", sector, 0, b"JNXFILE2", generation, len(payload),
                     (generation - 1) % 2, slot, len(name), crc32c(data_sector(payload)))
    sector[28:28 + len(name)] = name
    return seal(sector)


def provision(backing, files):
    """Preserve sectors outside explicitly initialized directory, commits and active banks."""
    if len(backing) % SECTOR or len(backing) // SECTOR < 1 + 4 * len(files):
        raise ValueError("volume too small or sector misalignment")
    image = set_sector(backing, 0, directory([name for name, _ in files]))
    for slot, (name, data) in enumerate(files):
        base = 1 + 4 * slot
        commit = record(slot, name, 1, data)
        image = set_sector(image, base, commit)
        image = set_sector(image, base + 1, commit)
        image = set_sector(image, base + 2, data_sector(data))
    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new disposable raw file")
    parser.add_argument("--file", nargs=2, action="append", required=True,
                        metavar=("BASENAME", "INPUT"), help="repeat for two to four named files")
    parser.add_argument("--sectors", type=int, default=23)
    args = parser.parse_args()
    if not 9 <= args.sectors <= 65536 or not 2 <= len(args.file) <= 4:
        parser.error("expected 9..65536 sectors and 2..4 files")
    files = []
    for name, filename in args.file:
        path = Path(filename)
        if not path.is_file():
            parser.error(f"expected a regular payload file: {path}")
        with path.open("rb") as f:
            files.append((name.encode("ascii"), f.read(SECTOR + 1)))
    image = provision(bytes(args.sectors * SECTOR), files)
    with args.output.open("xb") as f:
        f.write(image)


if __name__ == "__main__":
    main()
