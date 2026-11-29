"""Create seeded raw disks and compare native block readbacks against the host disk."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re


SECTOR_BYTES = 512


def parse_seed(text):
    if not re.fullmatch(r"(?:[0-9a-fA-F]{2})+", text):
        raise argparse.ArgumentTypeError("seed must be nonempty hexadecimal byte pairs")
    return bytes.fromhex(text)


def generated_sector(seed, index):
    data = b"JNOX native-block fixture v1\0" + seed + index.to_bytes(8, "little")
    return hashlib.shake_256(data).digest(SECTOR_BYTES)


def make(image, sectors, seed):
    if not 3 <= sectors < 2**64:
        raise ValueError("capacity must fit in u64 and contain at least three sectors")
    digest = hashlib.sha256()
    with image.open("xb") as disk:
        for index in range(sectors):
            block = generated_sector(seed, index)
            disk.write(block)
            digest.update(block)
    return {"capacity_sectors": sectors, "sector_bytes": SECTOR_BYTES, "disk_sha256": digest.hexdigest()}


def check(image, receipt_path, readbacks, seed):
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    if not isinstance(receipt, dict):
        raise ValueError("receipt must be an object")
    with image.open("rb") as disk:
        sectors, remainder = divmod(os.fstat(disk.fileno()).st_size, SECTOR_BYTES)
        if remainder or not 3 <= sectors < 2**64:
            raise ValueError("disk must contain at least three whole 512-byte sectors")
        if type(receipt.get("capacity_sectors")) is not int or receipt["capacity_sectors"] != sectors:
            raise ValueError("guest capacity differs from the disk")
        if type(receipt.get("sector_bytes")) is not int or receipt["sector_bytes"] != SECTOR_BYTES:
            raise ValueError("guest sector size differs from 512")
        indices = [0, sectors // 2, sectors - 1]
        measured = receipt.get("sectors")
        if (not isinstance(measured, list) or any(type(index) is not int for index in measured)
                or measured != indices):
            raise ValueError("expected exactly the first, middle and last sector indices in order")
        lengths = receipt.get("read_lengths")
        if (not isinstance(lengths, list) or any(type(length) is not int for length in lengths)
                or lengths != [SECTOR_BYTES] * len(indices)):
            raise ValueError("each guest read must return exactly 512 bytes")
        names = {f"sector-{index}.bin" for index in indices}
        if {p.name for p in readbacks.glob("sector-*.bin")} != names:
            raise ValueError("missing or unexpected sector readback files")
        digest = hashlib.sha256()
        if seed is None:
            for chunk in iter(lambda: disk.read(1024 * 1024), b""):
                digest.update(chunk)
        else:
            for index in range(sectors):
                block = disk.read(SECTOR_BYTES)
                if block != generated_sector(seed, index):
                    raise ValueError(f"disk sector {index} differs from the seeded fixture")
                digest.update(block)
        disk_hash = digest.hexdigest()
        if receipt.get("disk_sha256_before") != disk_hash or receipt.get("disk_sha256_after") != disk_hash:
            raise ValueError("disk SHA-256 must match before launch, after launch and at verification")
        sampled = set()
        for index in indices:
            disk.seek(index * SECTOR_BYTES)
            expected = disk.read(SECTOR_BYTES)
            if expected in sampled:
                raise ValueError("first, middle and last disk sectors must have distinct contents")
            sampled.add(expected)
            with (readbacks / f"sector-{index}.bin").open("rb") as readback:
                observed = readback.read(SECTOR_BYTES + 1)
            if len(expected) != SECTOR_BYTES or expected != observed:
                raise ValueError(f"readback length or contents differ at sector {index}")
    return {"capacity_sectors": sectors, "verified_sectors": indices,
            "verified_bytes": len(indices) * SECTOR_BYTES, "disk_sha256": disk_hash}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("make", help="create a new raw disk without overwriting an existing file")
    create.add_argument("image", type=Path)
    create.add_argument("--sectors", type=int, required=True)
    create.add_argument("--seed", type=parse_seed, required=True, metavar="HEX")
    verify = commands.add_parser("check", help="compare all reported bytes and the disk identity")
    verify.add_argument("image", type=Path)
    verify.add_argument("--receipt", type=Path, required=True)
    verify.add_argument("--readbacks", type=Path, required=True)
    verify.add_argument("--seed", type=parse_seed, metavar="HEX", help="also regenerate the entire fixture")
    args = parser.parse_args()
    try:
        if args.command == "make":
            result = make(args.image, args.sectors, args.seed)
        else:
            result = check(args.image, args.receipt, args.readbacks, args.seed)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
