"""Create a small receipt from retained local witness output. No VM is started."""
import argparse
import hashlib
import json
from pathlib import Path
import re


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def events(directory):
    return [json.loads(line) for line in (directory/"events.jsonl").read_text().splitlines()]


def capture(directory):
    rows = events(directory)
    keep = [row for row in rows if row["event"] != "pid1-stdout"]
    stdout = [row for row in rows if row["event"] == "pid1-stdout"]
    if stdout:
        keep.append({"event":"pid1-stdout-summary","task":stdout[0]["task"],"syscall":stdout[0]["x8"],
                     "fd":stdout[0]["x0"],"returned_bytes":[r["returned_bytes"] for r in stdout],
                     "bytes_sha256":sha(directory/"pid1-stdout.bin")})
    regs = (directory/"final-registers.txt").read_text()
    serial = (directory/"serial.log").read_text(encoding="utf-8",errors="replace")
    markers = [l for l in serial.splitlines() if "is a PL011" in l or "console [ttyAMA0] enabled" in l]
    data = dict(**read(directory/"result.json"), dtb=sha(directory/"guest.dtb"), serial_probe=list(dict.fromkeys(markers)),
                event_log_sha256=sha(directory/"events.jsonl"), stderr_bytes=(directory/"qemu.stderr").stat().st_size,
                final_pc=re.search(r"\bPC=([0-9A-Fa-f]+)", regs)[1], final_mode=re.search(r"\b(EL\d[ht])",regs)[1],
                events=keep)
    if (directory/"stage2.json").exists():
        leaves = read(directory/"stage2.json")
        data["stage2"] = {"leaves":len(leaves), "guest_ram_blocks":sum(v[1]==0x200000 for v in leaves.values()),
                          "device_pages":{hex(int(k)):hex(v[0]) for k,v in leaves.items() if v[1]==4096},
                          "decoded_sha256":sha(directory/"stage2.json")}
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("trial",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--earlier-sleep",type=Path,help="optional earlier controlled-sleep run directory")
    p.add_argument("--run-scripts",type=Path,help="directory of the exact scripts used for the build and VM run")
    a = p.parse_args()
    boots = a.trial / "boots"
    src = Path(__file__).absolute().parent
    run_src = a.run_scripts or src
    commits = (a.trial / "revisions.txt").read_text().splitlines()
    result = {"schema":1, "scope":"JNOX #501, offline AArch64 TCG, one emulated Cortex-A72",
              "host_commit_used":commits[0],"host_public_commit":"dbe7d44b65004b467c01e75e5183134bbfe5f19e",
              "host_tree":"397345369c617aa325b105a5fad6f5fa1973e76e","fixture_commit_used":commits[1],
              "fixture_public_commit":"96021d78d39abfe55170eca5ca4891d9213ee318",
              "fixture_tree":"3bb7dc5c68801938e534e00953e2db6c22977b7f","inputs":read(boots/"inputs.json"),
              "rustc":(a.trial/"rustc.txt").read_text().splitlines()[0],
              "observer_sha256":{f:sha(run_src/f) for f in ("witness.py","debugger.py","run.sh")},
              "distributed_observer_sha256":{f:sha(src/f) for f in ("witness.py","debugger.py","run.sh")},
              "original_challenges_swapped_and_rejected":read(boots/"pair.json")["swapped_challenges_rejected"],
              "boots":{name:capture(boots/name) for name in ("instrumented","repeat","controlled-sleep")},
              "rejected_layout":read(boots/"rejected-layout/result.json")}
    if a.earlier_sleep:
        rows = events(a.earlier_sleep)
        wanted = {"guest-sleep-start","guest-wfi","guest-sleep-return"}
        result["earlier_control"] = {"dtb":sha(a.earlier_sleep/"guest.dtb"),
            "result":read(a.earlier_sleep/"result.json"), "event_log_sha256":sha(a.earlier_sleep/"events.jsonl"),
            "events":[r for r in rows if r["event"] in wanted or r.get("phase")=="after-wfi"]}
    a.output.write_text(json.dumps(result,indent=2)+"\n")


if __name__ == "__main__":
    main()
