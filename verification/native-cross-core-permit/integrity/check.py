"""Build the pinned Rust receiver on the host and compare with an independent CRC sweep."""
import argparse
import hashlib
import itertools
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import zlib

CODEC_BLOB = "1033de829a4584742d8a6480b1d932b2e8d39f31"
GOLDEN = bytes.fromhex("01 01 2c 00 01 00 01 01 01 00 00 00 00 00 00 00 "
                      "01 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 "
                      "14 00 00 00 01 00 00 00 70 6e 56 e3")


def reference_counts():
    if zlib.crc32(GOLDEN[:40]) != int.from_bytes(GOLDEN[40:], "little"):
        raise ValueError("golden checksum")
    data = bytearray(GOLDEN[:40])
    struct.pack_into("<QQ", data, 16, 3, 20)
    data[36] = 0
    wire = data + struct.pack("<I", zlib.crc32(data))
    counts = []
    for weight in (1, 2):
        classes = [0] * (weight + 1)
        for bits in itertools.combinations(range(352), weight):
            altered = bytearray(wire)
            for bit in bits:
                altered[bit // 8] ^= 1 << (bit % 8)
            if zlib.crc32(altered[:40]) == int.from_bytes(altered[40:], "little"):
                raise ValueError(f"undetected accidental error in reference at bits {bits}")
            classes[sum(b >= 320 for b in bits)] += 1
        counts.extend(classes)
    return counts


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("codec", type=Path, help="sdk/native-safety-channel/src/lib.rs at the documented revision")
    args = p.parse_args()
    raw = args.codec.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest() != CODEC_BLOB:
        raise ValueError("receiver source differs from the pinned Git blob")
    reference = reference_counts()
    rustc = shutil.which("rustc") or str(Path.home()/".cargo"/"bin"/("rustc.exe" if os.name == "nt" else "rustc"))
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        source = root/"lib.rs"
        source.write_bytes(raw)
        library = root/"libpermit_sdk.rlib"
        binary = root/("verify.exe" if os.name == "nt" else "verify")
        subprocess.run([rustc, "--edition=2021", "--crate-type=rlib", "--crate-name=permit_sdk",
                        "-O", str(source), "-o", str(library)], check=True)
        subprocess.run([rustc, "--edition=2021", "-O", str(Path(__file__).with_name("receiver.rs")),
                        "--extern", f"permit_sdk={library}", "-o", str(binary)], check=True)
        counts = list(map(int, subprocess.check_output([str(binary)], text=True).split()))
    if counts != reference or counts != [320, 32, 51040, 10240, 496]:
        raise ValueError("Rust receiver and independent enumeration disagree")
    print(json.dumps({"codec_git_blob": CODEC_BLOB, "compiler": subprocess.check_output([rustc, "-V"], text=True).strip(),
                      "single_data": counts[0], "single_crc": counts[1], "pair_data": counts[2],
                      "pair_mixed": counts[3], "pair_crc": counts[4], "rejected": sum(counts),
                      "snapshot_preserved": sum(counts), "valid_continuation_accepted": sum(counts)}, indent=2))


if __name__ == "__main__":
    main()
