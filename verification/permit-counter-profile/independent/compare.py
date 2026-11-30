"""Summarize two offline independent.py outputs and executable-code identities."""
import argparse
import json
from pathlib import Path
import struct

from independent import PROFILES, ROLES, SOURCE, need, sha


def code_hash(path):
    elf = path.read_bytes()
    start, = struct.unpack_from("<Q",elf,40)
    width, count = struct.unpack_from("<HH",elf,58)
    blocks = []
    for i in range(count):
        section = struct.unpack_from("<II4QII2Q",elf,start+i*width)
        if section[1] == 1 and section[2] & 4:
            start_offset, size = section[4:6]
            blocks.append(elf[start_offset:start_offset+size])
    need(blocks,"no executable code")
    return sha(b"".join(blocks))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("first",type=Path)
    p.add_argument("repeat",type=Path)
    arg = p.parse_args()
    load = lambda name: json.loads((arg.repeat/name).read_text(encoding="utf-8-sig"))
    first, repeats = load("developer-replay.json"), load("independent-replay.json")
    matrix = {(pol,hz) for pol in ("fifo","rr") for hz in PROFILES}
    counted = {r["run"]:r for r in first if r["clock"]=="count0" and r["case"]=="arrival-same"}
    need(len(first)==14 and len(repeats)==8 and {(r["policy"],r["hz"]) for r in repeats} == matrix,
         "missing base or repeat cell")
    need(len(counted)==8 and {r["run"] for r in repeats} == set(counted),"primary matrix")
    fields = ("B","A","C","D","head","order","fall","sha256_wire","equality")
    for r in repeats:
        need(all(r[k]==counted[r["run"]][k] for k in fields),r["run"])
    codes = {}
    for path in [Path("cache")/"apps"/f"{r}.elf" for r in ROLES]+[
            Path("runs")/name/"kernel.elf" for name in sorted(counted)]:
        a, b = code_hash(arg.first/path), code_hash(arg.repeat/path)
        need(a == b, path.as_posix())
        codes[path.as_posix()] = a
    result = dict(guest_revision=SOURCE, primary_boots=len(first),independent_rebuild_boots=len(repeats),
                  equality_by_profile=[dict(hz=f, equal=sum(r["equality"]=="exact" for r in repeats if r["hz"]==f),
                                            repeated_policies=2) for f in PROFILES],
                  matched_counted_repetitions=len(repeats), matched_fields=list(fields),
                  authenticated_uart_ram_rows=sum(r["rows"] for r in first+repeats),
                  code_section_sha256=codes, controls=load("negative-results.json"))
    print(json.dumps(result,indent=2))


if __name__ == "__main__":
    main()
