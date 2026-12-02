"""Exhaustive single- and double-bit accidental corruption sweep for JNOX #531.

Wire contract: docs/native-safety-channel.en-ko.md at 0ded0d84.
Run with Python 3.8+ and compare stdout to permit_crc_oracle.expected.json.
"""

import itertools
import json
import struct
import zlib


def make_frame(sequence, issue_ticks, permit):
    protected = struct.pack(
        "<BBHHHQQQIB3x", 1, 1, 44, 1, 0x0101, 1, sequence, issue_ticks, 20, permit
    )
    return protected + zlib.crc32(protected).to_bytes(4, "little")


def crc_matches(frame):
    return zlib.crc32(frame[:40]).to_bytes(4, "little") == frame[40:]


def sweep(frame, order):
    cases = {"data_only": 0, "mixed": 0, "crc_only": 0}
    undetected = cases.copy()
    for positions in itertools.combinations(range(len(frame) * 8), order):
        damaged = bytearray(frame)
        for position in positions:
            damaged[position // 8] ^= 1 << (position % 8)
        if positions[-1] < 320:
            group = "data_only"
        elif positions[0] >= 320:
            group = "crc_only"
        else:
            group = "mixed"
        cases[group] += 1
        if crc_matches(damaged):
            undetected[group] += 1
    return {"cases": cases, "undetected": undetected}


def main():
    golden = bytes.fromhex(
        "01 01 2c 00 01 00 01 01  01 00 00 00 00 00 00 00 "
        "01 00 00 00 00 00 00 00  00 00 00 00 00 00 00 00 "
        "14 00 00 00 01 00 00 00  70 6e 56 e3"
    )
    if make_frame(1, 0, 1) != golden or not crc_matches(golden):
        raise SystemExit("Golden frame mismatch")
    successor = make_frame(3, 20, 0)
    single = sweep(successor, 1)
    double = sweep(successor, 2)
    print(json.dumps({
        "golden_crc": hex(zlib.crc32(golden[:40])),
        "successor_crc": hex(zlib.crc32(successor[:40])),
        "successor_frame_hex": successor.hex(),
        "single": single,
        "double": double,
        "total_cases": sum(single["cases"].values()) + sum(double["cases"].values()),
    }, indent=2))
    if any(single["undetected"].values()) or any(double["undetected"].values()):
        raise SystemExit("Undetected corruption")


if __name__ == "__main__":
    main()
