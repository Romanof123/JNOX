"""Check external x86 supervision policies and isolation latency in live QEMU or saved UART."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from check_x86_supervision import EVENT, digest, require, save


PERIOD = (80_000, 160_000)
SOFT = (65_000, 18_000)
HARD = {"early": 25_000, "late": 45_000, "off": 0}
CASES = (("early", "normal"), ("early", "omit"), ("late", "omit"), ("off", "omit"),
         ("early", "spin"), ("early", "block"))
# For the same C workload, vary only the external deadline and its action.
# Values are C deadline (us), encoded deadline action, missing-signal cutoff (us).
DEADLINE_POLICIES = {"report": (18_000, 1, 0), "silent": (18_000, 0, 45_000),
                     "strict18": (18_000, 2, 0), "strict35": (35_000, 2, 0)}
DEADLINE_CASES = (("report", "omit"), ("silent", "omit"), ("strict18", "normal"),
                  ("strict18", "omit"), ("strict35", "omit"))
U64_MAX = (1 << 64) - 1
DETECTION_BUDGET = 12_000
ISOLATION_BUDGET = 15_000


def config_line(tag, *fields):
    return tag + " " + " ".join(f"{field:016x}" for field in fields)


def settings(policy):
    if policy in DEADLINE_POLICIES:
        return DEADLINE_POLICIES[policy]
    return SOFT[1], int(bool(HARD[policy])), HARD[policy]


def parse(lines, policy):
    soft, action, hard = settings(policy)
    header = ["JNOX x86_64 LONG MODE", "SUPERVISION",
              config_line("CFG", 0, PERIOD[0], SOFT[0], 8),
              config_line("CFG", 1, PERIOD[1], soft, 4),
              config_line("POL", 0, PERIOD[0], SOFT[0], 70_000, 8),
              config_line("POL", 1, PERIOD[1], soft, hard, 7)]
    if policy in DEADLINE_POLICIES:
        header.extend([config_line("DLA", 0, 1), config_line("DLA", 1, action)])
    require(lines[:len(header)] == header, "observed policy configuration mismatch")
    require(lines[-1:] == ["JNOX x86_64 READY"], "missing firmware completion")
    groups = defaultdict(list)
    previous_time = 0
    for index, line in enumerate(lines[len(header):-1]):
        match = EVENT.fullmatch(line)
        require(match, f"unexpected record {line!r}")
        pid, job, now, value = (int(s, 16) for s in match.groups()[1:])
        require(now >= previous_time, f"clock order error {line}")
        previous_time = now
        groups[pid, job].append((match[1], now, value, index))
    return groups


def verify(lines, policy, mode):
    require((policy, mode) in CASES + DEADLINE_CASES, "unknown test case")
    groups = parse(lines, policy)
    soft, action, hard = settings(policy)
    isolated = mode != "normal" and (hard != 0 or action == 2)
    loaded = mode in ("spin", "block")
    expected_jobs = [(pid, job) for pid, count in [(0, 8), (1, 2 if isolated else 4)]
                     for job in range(1, count + 1)]
    require(set(groups) == set(expected_jobs), "missing/extra job or victim ran after isolation")
    epoch = groups[0, 1][0][2]
    jobs = []
    by_key = {}
    previous_end = [-1, -1]
    for pid, job in expected_jobs:
        raw = groups[pid, job]
        row = {tag: (now, val, index) for tag, now, val, index in raw}
        by_key[pid, job] = row
        # Branch only on expected external configuration, independently of guest event names.
        victim = (pid, job) == (1, 2) and mode != "normal"
        dead_peer = not pid and isolated and job in (5, 7)
        blocked_peer = not pid and loaded and job == 3
        tags = ["RELEASE", "START"]
        if pid:
            tags += ["WORD", mode.upper() if victim and loaded else "REPLY"]
        elif job % 2:
            if not dead_peer:
                tags += ["CALL"]
            tags += ["ERR" if dead_peer or blocked_peer else "WORD"]
        if not victim:
            tags.append("COMPLETE")
        elif action:
            tags.append("MISS_IRQ")
        if victim and isolated:
            tags += ["CPU_IRQ", "BLOCKED_IRQ", "PEER_BLOCKED_IRQ", "FAULT", "ISOLATED"]
        if (pid, job) == (0, 8) or (pid, job) == (1, 4):
            tags.append("EXIT")
        require([ev[0] for ev in raw] == tags, f"pid {pid} job {job}: expected {tags}, saw {[ev[0] for ev in raw]}")
        nominal = epoch + (job - 1) * PERIOD[pid]
        deadline = nominal + (soft if pid else SOFT[0])
        release, target, index = row["RELEASE"]
        require(target == nominal and index > previous_end[pid], f"incorrect release phase/lifetime pid {pid} job {job}")
        start, start_due, _ = row["START"]
        require(nominal <= release <= start <= deadline and start_due == deadline,
                f"incorrect release or start deadline pid {pid} job {job}")
        if "WORD" in row:
            value = 0xa000 + job*2-1 if pid else 0xb000 + job
            require(row["WORD"][1] == value, f"wrong peer word pid {pid} job {job}")
        if "CALL" in row:
            require(row["CALL"][1] == 0xa000 + job, f"wrong request job {job}")
        if "REPLY" in row:
            require(row["REPLY"][1] == 0xb000 + 2*job-1, f"wrong reply job {job}")
        if "ERR" in row:
            # SyncIpc returns EPIPE both when aborting a waiting caller and when
            # a new call targets an exited server; the IRQ and CALL log distinguish them.
            require(row["ERR"][1] == (-32) % (1<<64), f"wrong peer error job {job}")
        if victim and loaded:
            require(row[mode.upper()][1] == 0, "wrong workload marker")
        if "EXIT" in row:
            require(row["EXIT"][1] == 0, f"application exited with error pid {pid}")
        previous_end[pid] = raw[-1][3]
        end = None
        if not victim or action:
            terminal = "MISS_IRQ" if victim else "COMPLETE"
            end, end_due, _ = row[terminal]
            require(end_due == deadline and ((end > deadline) if victim else (end <= deadline)),
                    f"incorrect {terminal} timing pid {pid} job {job} at {end}, deadline {deadline}")
        jobs.append(dict(pid=pid, job=job, nominal_us=nominal, release_us=release, start_us=start,
                         deadline_us=deadline, release_delay_us=release-nominal, start_delay_us=start-nominal,
                         complete_us=None if victim else end, miss_us=end if victim else None,
                         completion_margin_us=None if victim else deadline-end))

    for slow in range(1, (2 if isolated else 4) + 1):
        caller = by_key[0, slow*2-1]
        server = by_key[1, slow]
        require(caller["CALL"][2] < server["WORD"][2], f"request not received round {slow}")
        if "REPLY" in server:
            require(server["REPLY"][2] < caller["WORD"][2], f"reply not consumed round {slow}")

    fault = None
    if isolated:
        victim = by_key[1, 2]
        cutoff = epoch + PERIOD[1] + (soft if action == 2 else hard)
        detected, due, _ = victim["FAULT"]
        revoked, iso_due, iso_index = victim["ISOLATED"]
        require(due == iso_due == cutoff and cutoff < detected <= revoked, "wrong absolute hard fault threshold")
        for tag, value in [("CPU_IRQ", 1 if mode == "spin" else U64_MAX),
                           ("BLOCKED_IRQ", int(mode == "block")),
                           ("PEER_BLOCKED_IRQ", int(loaded))]:
            require(victim[tag][:2] == (detected, value), f"wrong execution context at cutoff: {tag}")
        require(detected - cutoff <= DETECTION_BUDGET, f"detection budget exceeded: {detected-cutoff} us")
        require(revoked - cutoff <= ISOLATION_BUDGET, f"isolation budget exceeded: {revoked-cutoff} us")
        require(all(ev[3] <= iso_index for (pid, _), records in groups.items() if pid == 1 for ev in records),
                "victim event after isolation")
        for job in ((3, 5, 7) if loaded else (5, 7)):
            require(by_key[0, job]["ERR"][2] > iso_index, "dead-peer error preceded isolation")
        peer_report = by_key[0, 3]["ERR"][0] if loaded else None
        next_peer = [j for j in jobs if j["pid"] == 0 and j["nominal_us"] > revoked]
        require(next_peer and all(j["complete_us"] <= j["deadline_us"] for j in next_peer),
                "missing healthy work after isolation")
        fault = dict(cutoff_us=cutoff, detection_us=detected, isolation_us=revoked,
                     cutoff_to_detection_us=detected-cutoff, detection_to_isolation_us=revoked-detected,
                     cutoff_to_isolation_us=revoked-cutoff, blocked_peer_error_us=peer_report,
                     cutoff_to_blocked_peer_error_us=peer_report-cutoff if loaded else None,
                     cutoff_to_next_peer_start_us=next_peer[0]["start_us"]-cutoff,
                     cutoff_to_next_peer_complete_us=next_peer[0]["complete_us"]-cutoff,
                     healthy_jobs_after_isolation=[j["job"] for j in next_peer])
    return dict(policy=policy, mode=mode, jobs=jobs, fault=fault)


def live(args):
    require(args.repeats >= 1, "repeat count must be positive")
    out = args.output_dir.resolve()
    out.mkdir(parents=True, exist_ok=False)
    reports = []
    failures = []
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        inputs = {"kernel.elf": args.kernel, "fast.elf": args.rust, "slow.elf": args.c}
        cases = DEADLINE_CASES if args.deadline_actions else CASES
        inputs.update({f"{p}.bin": args.policy_dir / f"{p}.bin" for p, _ in cases})
        for name, src in inputs.items():
            shutil.copyfile(src, stage / name)
        subprocess.run(["objcopy", "-O", "elf32-i386", "kernel.elf", "multiboot.elf"], cwd=stage, check=True)
        hashes = {f.name: digest(f) for f in stage.iterdir()}
        base = ["qemu-system-x86_64", "-machine", "pc,accel=tcg", "-cpu", "qemu64",
                "-smp", "1", "-m", "64M", "-nodefaults", "-display", "none", "-serial", "stdio",
                "-monitor", "none", "-no-reboot", "-device", "isa-debug-exit,iobase=0xf4,iosize=0x04",
                "-kernel", "multiboot.elf"]
        if args.firmware_dir:
            base.extend(["-L", str(args.firmware_dir.resolve())])
        save(out / "inputs.json", dict(hashes=hashes, repeats_per_case=args.repeats,
             detection_budget_us=DETECTION_BUDGET, isolation_budget_us=ISOLATION_BUDGET,
             qemu_version=subprocess.check_output([base[0], "--version"], text=True).splitlines()[0]))
        for boot in range(1, args.repeats + 1):
            for policy, mode in cases:
                stem = f"{boot:02}-{policy}-{mode}"
                argv = base + ["-initrd", f"fast.elf,slow.elf,{policy}.bin", "-append", f"supervision={mode}"]
                exit_code = None
                try:
                    run = subprocess.run(argv, cwd=stage, capture_output=True, timeout=20)
                    stdout, stderr, exit_code = run.stdout, run.stderr, run.returncode
                except subprocess.TimeoutExpired as exc:
                    stdout, stderr = exc.stdout or b"", exc.stderr or b""
                uart = out / f"{stem}.uart"
                uart.write_bytes(stdout)
                (out / f"{stem}.stderr").write_bytes(stderr)
                meta = dict(boot=boot, policy=policy, mode=mode, argv=argv, raw_uart=uart.name,
                            exit_code=exit_code, uart_sha256=digest(uart))
                save(out / f"{stem}.run.json", meta)
                try:
                    require(exit_code == 33, f"QEMU exit {exit_code} (None means timeout)")
                    report = verify(stdout.decode("ascii").splitlines(), policy, mode)
                except ValueError as exc:
                    failures.append(dict(**meta, error=str(exc)))
                    print(f"{stem}: FAIL {exc}", flush=True)
                    continue
                report.update(boot=boot, raw_uart=uart.name, exit_code=exit_code)
                reports.append(report)
                save(out / f"{stem}.json", report)
                print(f"{stem}: PASS", flush=True)
    faults = [r["fault"] for r in reports if r["fault"] is not None]
    peaks = {}
    for metric in ("cutoff_to_detection_us", "cutoff_to_isolation_us",
                   "detection_to_isolation_us", "cutoff_to_blocked_peer_error_us"):
        peaks[metric] = max((f[metric] for f in faults if f[metric] is not None), default=None)
    save(out / "results.json", dict(hashes=hashes, runs=reports, failures=failures, maxima_us=peaks))
    require(not failures, f"{len(failures)} failed boots; see {out / 'results.json'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    replay = sub.add_parser("replay")
    replay.add_argument("uart", type=Path)
    replay.add_argument("--policy", choices=(*HARD, *DEADLINE_POLICIES), required=True)
    replay.add_argument("--mode", choices=("normal", "omit", "spin", "block"), required=True)
    run = sub.add_parser("run")
    for name in ("kernel", "rust", "c"):
        run.add_argument(name, type=Path)
    run.add_argument("--deadline-actions", action="store_true")
    run.add_argument("--policy-dir", type=Path, required=True)
    run.add_argument("--firmware-dir", type=Path)
    run.add_argument("--output-dir", type=Path, required=True)
    run.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    try:
        if args.action == "run":
            live(args)
        else:
            print(json.dumps(verify(args.uart.read_bytes().decode("ascii").splitlines(),
                                    args.policy, args.mode), indent=2))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
