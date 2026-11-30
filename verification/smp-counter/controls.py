"""Exercise the offline checker with copies of an actual capture."""
import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
from run import check, save, sha


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("capture", type=Path)
    p.add_argument("--out", type=Path, help="write the offline control results to a new JSON file")
    args = p.parse_args()
    original = args.capture
    baseline = check(original)
    if not (baseline["ordered"] and baseline["progress"]):
        raise ValueError("these mutation controls require an ordered baseline with observed progress")
    results = {}
    for case in ("relabel-profile", "change-tcg", "stderr-change", "timeout", "missing-sample",
                 "wrong-affinity", "wrong-hz", "shared-stack", "unexpected-mmu", "reverse", "tie"):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp)
            for name in ("run.json", "uart.bin", "qemu.stderr"):
                shutil.copyfile(original / name, target / name)
            rec = json.loads((target / "run.json").read_bytes())
            if case == "relabel-profile":
                rec["profile"] = "default-multi" if rec["profile"] == "count0-single" else "count0-single"
            elif case == "change-tcg":
                rec["argv"][rec["argv"].index("-accel") + 1] = "tcg"
            elif case == "stderr-change":
                (target / "qemu.stderr").write_bytes(b"altered stderr")
            elif case == "timeout":
                rec["timed_out"] = True
            else:
                uart = target / "uart.bin"
                rows = [s.split() for s in uart.read_text("ascii").splitlines()]
                if case == "missing-sample":
                    del rows[4]
                elif case == "wrong-affinity":
                    rows[2][2] = rows[0][2]
                elif case == "wrong-hz":
                    rows[2][3] = "10000"
                elif case == "shared-stack":
                    rows[2][5] = rows[0][5]
                    rec["stacks"][1] = rec["stacks"][0]
                elif case == "unexpected-mmu":
                    rows[2][7] = str(int(rows[2][7]) | 1)
                else:
                    # B is the peer's first read; tie it to A or place it one tick earlier.
                    rows[4][3] = str(int(rows[4][2]) - int(case == "reverse"))
                uart.write_bytes(("\n".join(" ".join(row) for row in rows) + "\n").encode())
                rec["uart_sha256"] = sha(uart)
            save(target / "run.json", rec)
            try:
                result = check(target)
            except ValueError as exc:
                if case in ("tie", "reverse"):
                    raise
                results[case] = f"rejected: {exc}"
            else:
                if case == "reverse" and not result["ordered"] and result["pairs"]["A0_B1"]["reversals"] > 0:
                    results[case] = "reported reversal"
                elif case == "tie" and result["ordered"] and result["pairs"]["A0_B1"]["ties"] > 0:
                    results[case] = "reported tie"
                else:
                    raise ValueError(f"unexpected acceptance for {case}")
    report = dict(profile=baseline["profile"], original_uart_sha256=baseline["uart_sha256"], controls=results)
    if args.out:
        with args.out.open("x") as stream:
            json.dump(report, stream, indent=2)
            stream.write("\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
