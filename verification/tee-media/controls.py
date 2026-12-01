"""Mutate real raw observations in memory; require rejection at the corresponding semantic check."""
import argparse
from copy import deepcopy
import json
from pathlib import Path

from replay import check_controller, check_counts, check_cpu, check_uart, load


def controls(packet):
    rejected = {}
    def reject(label, test, *args):
        try:
            test(*args)
        except ValueError as exc:
            rejected[label] = str(exc)
            return
        raise ValueError("accepted the negative control " + label)

    raw = (packet / "good/block.trace").read_text()
    reject("LBA0", check_controller, raw.replace("sector 1 nsectors", "sector 0 nsectors"), "good")
    reject("double-read", check_controller, raw + raw, "good")
    reject("drop-device-read", check_controller, "", "good")
    eio = (packet / "eio/block.trace").read_text()
    reject("successful-backend-on-EIO", check_controller, eio.replace("ret -5", "ret 0"), "eio")
    reject("successful-completion-on-EIO", check_controller, eio.replace("status 1", "status 0"), "eio")
    reject("traffic-without-device", check_controller, eio, "absent")
    stats = load(packet / "good/qmp-stats.json")
    stats["begin"] = stats["complete"]
    reject("read-before-BEGIN", check_counts, stats, "good")

    uart = (packet / "good/uart.bin").read_bytes()
    windows = check_uart(uart, "good")
    wrong = (packet / "bad/uart.bin").read_bytes().replace(b"status=-74", b"status=0")
    reject("accepted-incorrect-word", check_uart, wrong, "bad")
    reject("fabricated-EIO-for-absent-device", check_uart,
           (packet / "absent/uart.bin").read_bytes().replace(b"status=-19", b"status=-5"), "absent")
    events = [json.loads(line) for line in (packet / "good/cpu.jsonl").read_text().splitlines()]
    sites = load(packet / "good/boot.json")["sites"]
    def mutate(label, edit):
        changed = deepcopy(events)
        edit(changed)
        reject(label, check_cpu, changed, sites, "good", windows)
    callback = next(i for i, row in enumerate(events) if row["at"] == "jnox_tee_storage_smc" and row["regs"][0] == 0xc3004a11)
    mutate("missing-secure-entry", lambda rows: rows.pop(callback + 3))
    mutate("wrong-ticket", lambda rows: rows[callback]["regs"].__setitem__(1, 2))
    mutate("normal-world-selected", lambda rows: rows[callback + 2].update(scr=1))
    mutate("wrong-return-PC", lambda rows: rows[callback + 7].update(elr=rows[callback]["pc"]))
    mutate("modified-DMA-body", lambda rows: rows[callback]["dma"]["contents"].__setitem__(1, "00" * 512))
    mutate("wrong-device-status", lambda rows: rows[callback]["dma"]["contents"].__setitem__(2, "01"))
    mutate("wrong-final-POLL", lambda rows: rows[-1]["regs"].__setitem__(1, 0x43464731))
    return rejected


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    outcomes = controls(args.packet)
    if args.out:
        args.out.write_text(json.dumps(outcomes, indent=2) + "\n")
    print(f"PASS {len(outcomes)} rejected observations")
