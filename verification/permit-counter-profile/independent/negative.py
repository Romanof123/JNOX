"""Run offline evidence mutations on temporary copies of one real 10 kHz repeat."""
import argparse
import json
import shutil
import struct
import tempfile
from pathlib import Path

from independent import Memory, audit, sha, timing


def save(path, obj):
    path.write_text(json.dumps(obj), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    args = parser.parse_args()
    original = args.lab/"runs"/"count0-rr-10000"
    baseline = audit(args.lab, original)
    results = {}
    d = baseline["D"]
    for name, inputs, expected in (
        ("contains-deadline", (d-1,d+1,d,d), "inconclusive"),
        ("touches-right", (d-1,d,d,d), "inconclusive"),
        ("touches-left", (d,d+1,d,d), "inconclusive"),
        ("late-check", (d,d,d+1,d), "disproven"),
        ("earlier-publish", (d-1,d-1,d,d), "disproven"),
        ("same-wrong-tick", (d+1,d+1,d+1,d), "disproven"),
    ):
        actual = timing(*inputs)
        if actual != expected:
            raise ValueError(name)
        results[name] = actual
    launch = json.loads((original/"launch.json").read_bytes())
    mem = Memory(original, launch["ram_base"], args.lab/"cache"/"apps")
    journal_addr = mem.lookup("6safety3LOG")[0]
    for name, wanted in (
        ("printed-check-timestamp-only","UART differs"),
        ("rescaled-printed-frequency-and-cpu-argument","scheduler budgets"),
        ("swapped-claimed-policy-and-quantum","scheduler budgets"),
        ("fabricated-empty-queue-consistent-in-RAM-and-UART","observed queue"),
        ("falsified-terminal-device-readback","terminal low"),
        ("retagged-protected-frame-issued-time","snapshot equals"),
    ):
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp)/"copy"
            shutil.copytree(original,dest)
            uart = (dest/"uart.bin").read_text(encoding="ascii").splitlines()
            receipt = json.loads((dest/"session.json").read_bytes())
            config = json.loads((dest/"launch.json").read_bytes())
            package = json.loads((dest/"manifest.json").read_bytes())
            journal_indices = [i for i,s in enumerate(uart) if s.startswith("NATIVE SAFETY EVENT ")]
            raw = bytearray((dest/"ram.bin").read_bytes())
            def change_row(kind, predicate, index, new, mirror=False):
                for j, i in enumerate(journal_indices):
                    row = list(map(int,uart[i].split()[3:]))
                    if row[0] == kind and predicate(row):
                        row[index] = new
                        uart[i] = "NATIVE SAFETY EVENT "+" ".join(map(str,row))
                        if mirror:
                            struct.pack_into("<10Q",raw,journal_addr-mem.base+j*80,*row)
                        return
                raise ValueError("missing mutation target")
            if name == "printed-check-timestamp-only":
                change_row(3,lambda e: True,2,d+1)
            elif name == "rescaled-printed-frequency-and-cpu-argument":
                config["argv"][config["argv"].index("-cpu")+1] = "cortex-a72,cntfrq=100000"
                config["requested_hz"] = receipt["guest_hz"] = 100_000
                package["quantum_ticks"] = 1000
                change_row(1,lambda e: True,2,100_000,True)
            elif name == "swapped-claimed-policy-and-quantum":
                config["policy"] = package["policy"] = "fifo"
                package["quantum_ticks"] = None
            elif name == "fabricated-empty-queue-consistent-in-RAM-and-UART":
                for field in (5,6,7):
                    change_row(17,lambda e: e[2]==d and e[4]==3,field,0,True)
            elif name == "retagged-protected-frame-issued-time":
                change_row(7,lambda e: e[2]==16,7,d-1,True)
            else:
                (dest/"enable.bin").write_bytes(struct.pack("<Q",1))
            (dest/"uart.bin").write_bytes(("\n".join(uart)+"\n").encode("ascii"))
            (dest/"ram.bin").write_bytes(raw)
            save(dest/"manifest.json",package)
            save(dest/"launch.json",config)
            for key in receipt["hashes"]:
                receipt["hashes"][key] = sha((dest/key).read_bytes())
            save(dest/"session.json",receipt)
            try:
                audit(args.lab,dest)
            except ValueError as exc:
                if wanted not in str(exc):
                    raise ValueError(f"{name}: expected {wanted}, got {exc}") from exc
                results[name] = str(exc)
            else:
                raise ValueError("false acceptance: "+name)
    print(json.dumps(results,indent=2))


if __name__ == "__main__":
    main()
