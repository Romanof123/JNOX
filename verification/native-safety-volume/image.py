"""Offline provisioner for the one-file JNXSAFE1 virtual reference volume."""
import argparse
from pathlib import Path
import struct

SECTOR = 512


def crc32c(data):
    value = 0xffffffff
    for byte in data:
        value ^= byte
        for _ in range(8):
            value = (value >> 1) ^ (0x82f63b78 if value & 1 else 0)
    return value ^ 0xffffffff


def data_sector(payload):
    if len(payload) > SECTOR:
        raise ValueError("configuration file exceeds 512 bytes")
    return payload.ljust(SECTOR, b"\0")


def header(generation, payload):
    if not 1 <= generation < 2**64:
        raise ValueError("generation must fit a nonzero u64")
    sector = bytearray(SECTOR)
    struct.pack_into("<8sQIB3xI", sector, 0, b"JNXSAFE1", generation, len(payload),
                     (generation - 1) % 2, crc32c(data_sector(payload)))
    struct.pack_into("<I", sector, 508, crc32c(sector[:508]))
    return bytes(sector)


def set_sector(image, lba, contents):
    start = lba * SECTOR
    if len(contents) != SECTOR or start < 0 or start + SECTOR > len(image):
        raise ValueError("invalid sector extent")
    return image[:start] + contents + image[start + SECTOR:]


def provision(backing, payload):
    if len(backing) < 3 * SECTOR or len(backing) % SECTOR:
        raise ValueError("reference volume needs at least three whole sectors")
    return set_sector(set_sector(backing, 1, data_sector(payload)), 0, header(1, payload))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new, disposable raw file")
    parser.add_argument("payload", type=Path, help="initial bytes of /safe/config")
    parser.add_argument("--sectors", type=int, default=17)
    args = parser.parse_args()
    if not 3 <= args.sectors <= 65536:
        parser.error("the offline test provisioner accepts 3..65536 sectors")
    if not args.payload.is_file():
        parser.error("expected a regular payload file")
    with args.payload.open("rb") as stream:
        payload = stream.read(SECTOR + 1)
    image = provision(bytes(args.sectors * SECTOR), payload)
    with args.output.open("xb") as stream:
        stream.write(image)


if __name__ == "__main__":
    main()
