"""Run or replay the single-vCPU, two-ELF x86 supervision workload."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


PERIOD_US = (40000, 80000)
DEADLINE_US = (30000, 55000)
JOBS = (8, 4)
HEX = r"([0-9a-f]{16})"
EVENT = re.compile(r"EV ([A-Z_]+) " + " ".join([HEX] * 4))
MODES = ("normal", "omit")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(lines, mode):
    require(mode in MODES, "unknown test mode")
    require(len(lines) > 3 and lines[0] == "JNOX x86_64 LONG MODE", "missing boot")
    require(lines[-1] == "JNOX x86_64 READY", "missing READY")
    require(lines[1] == "SUPERVISION", "wrong supervision profile")
    for pid in (0, 1):
        config = (pid, PERIOD_US[pid], DEADLINE_US[pid], JOBS[pid])
        require(lines[2+pid] == "CFG " + " ".join(f"{i:016x}" for i in config),
                f"incorrect kernel supervision policy for pid {pid}")
    history = {}
    events = []
    previous_time = 0
    for line in lines[4:-1]:
        match = EVENT.fullmatch(line)
        require(match, f"unexpected UART record {line!r}")
        tag = match[1]
        pid, job, now, value = (int(field, 16) for field in match.groups()[1:])
        require(pid in (0, 1) and 1 <= job <= JOBS[pid], f"unknown job in {line}")
        require(now >= previous_time, f"guest clock moved backwards at {line}")
        previous_time = now
        event = (tag, now, value, len(events))
        history.setdefault((pid, job), []).append(event)
        events.append(event)

    rows = []
    releases = {}
    words = {}
    miss = None
    summaries = []
    for pid, count in enumerate(JOBS):
        previous_finish = -1
        starts = []
        job_rows = []
        for job in range(1, count + 1):
            observed = history.get((pid, job), [])
            has_word = pid == 1 or job % 2 == 1
            missed = mode == "omit" and (pid, job) == (1, 2)
            exchange = ["WORD", "REPLY"] if pid else ["CALL", "WORD"]
            tags = ["RELEASE", "START"] + (exchange if has_word else [])
            tags.append("MISS_IRQ" if missed else "COMPLETE")
            if job == count:
                tags.append("EXIT")
            require([ev[0] for ev in observed] == tags,
                    f"pid {pid} job {job}: expected {tags}, saw {[ev[0] for ev in observed]}")
            group = {tag: (now, value, index) for tag, now, value, index in observed}
            released, nominal, release_index = group["RELEASE"]
            started, deadline, _ = group["START"]
            require(release_index > previous_finish, f"pid {pid} overlapping generations")
            if job == 1:
                releases[pid] = nominal
            require(nominal == releases[pid] + (job - 1) * PERIOD_US[pid],
                    f"pid {pid} job {job} nominal release drift")
            require(deadline == nominal + DEADLINE_US[pid], f"pid {pid} job {job} wrong deadline")
            require(nominal <= released <= started <= deadline, f"pid {pid} job {job} late start")
            if has_word:
                received, word, index = group["WORD"]
                expected_word = 0xa000 + 2 * job - 1 if pid else 0xb000 + job
                require(word == expected_word and received <= deadline,
                        f"pid {pid} job {job} wrong or late IPC word")
                sent_tag = "REPLY" if pid else "CALL"
                _, sent, sent_index = group[sent_tag]
                expected_sent = 0xb000 + 2*job-1 if pid else 0xa000+job
                require(sent == expected_sent, f"pid {pid} job {job} wrong sent IPC word")
                words[pid, job] = (index, sent_index)
            finish, reported_deadline, previous_finish = group["MISS_IRQ" if missed else "COMPLETE"]
            require(reported_deadline == deadline, f"pid {pid} job {job} mismatched deadline")
            require((finish > deadline) if missed else (finish <= deadline),
                    f"pid {pid} job {job} incorrect completion/expiry observation")
            if missed:
                miss = finish
            if job == count:
                require(group["EXIT"][1] == 0, f"pid {pid} exit failed")
            starts.append(started)
            job_rows.append(dict(pid=pid, job=job, nominal_us=nominal, release_us=released,
                                 user_start_observed_us=started, deadline_us=deadline,
                                 complete_us=None if missed else finish, violation_us=finish if missed else None,
                                 release_delay_us=released-nominal, start_delay_us=started-nominal,
                                 response_us=None if missed else finish-nominal,
                                 deadline_margin_us=None if missed else deadline-finish,
                                 detection_delay_us=finish-deadline if missed else None))
        spacings = [later - prior for prior, later in zip(starts, starts[1:])]
        release_spacings = [later["release_us"] - prior["release_us"]
                            for prior, later in zip(job_rows, job_rows[1:])]
        summaries.append(dict(pid=pid, releases=count, completions=sum(r["complete_us"] is not None for r in job_rows),
                              period_us=PERIOD_US[pid], relative_deadline_us=DEADLINE_US[pid],
                              min_start_spacing_us=min(spacings), max_start_spacing_us=max(spacings),
                              min_release_spacing_us=min(release_spacings),
                              max_release_spacing_us=max(release_spacings),
                              max_start_delay_us=max(r["start_delay_us"] for r in job_rows),
                              max_release_delay_us=max(r["release_delay_us"] for r in job_rows),
                              min_completion_margin_us=min(r["deadline_margin_us"] for r in job_rows
                                                           if r["deadline_margin_us"] is not None)))
        rows.extend(job_rows)
    require(releases[0] == releases[1], "different first nominal releases")
    for job in range(1, JOBS[1]+1):
        response, call = words[0, 2*job-1]
        received, reply = words[1, job]
        require(call < received < reply < response, f"incorrect IPC causality round {job}")
    after_fault = [r["job"] for r in rows if r["pid"] == 0 and miss is not None and r["release_us"] > miss]
    if mode == "omit":
        require(after_fault, "no subsequent healthy release after actual fault detection")
    return dict(mode=mode, units="microseconds", apps=summaries, jobs=rows, observed_miss_us=miss,
                healthy_jobs_released_and_completed_after_fault=after_fault)


def save(path, record):
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def live(args):
    if args.repeats < 1:
        raise ValueError("repeats must be positive")
    # Keep the exact boot inputs stable between the control and injection.
    out = args.output_dir
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        images = (args.kernel, args.rust, args.c)
        names = ("kernel.elf", "fast.elf", "slow.elf")
        for image, name in zip(images, names):
            shutil.copyfile(image, stage / name)
        hashes = {name:digest(stage / name) for name in names}
        subprocess.run(["objcopy", "-O", "elf32-i386", "kernel.elf", "multiboot.elf"], cwd=stage, check=True)
        hashes["multiboot.elf"] = digest(stage / "multiboot.elf")
        command = ["qemu-system-x86_64", "-machine", "pc,accel=tcg", "-cpu", "qemu64", "-smp", "1",
                   "-m", "64M", "-nodefaults", "-display", "none", "-serial", "stdio", "-monitor", "none",
                   "-no-reboot", "-device", "isa-debug-exit,iobase=0xf4,iosize=0x04",
                   "-kernel", "multiboot.elf", "-initrd", "fast.elf,slow.elf"]
        if args.firmware_dir:
            command.extend(["-L", str(args.firmware_dir.resolve())])
        save(out/"inputs.json", dict(hashes=hashes, command=command, repeats_per_mode=args.repeats,
                                     qemu_version=subprocess.check_output([command[0], "--version"], text=True).splitlines()[0]))
        reports = []
        for run_id in range(1, args.repeats+1):
            for mode in MODES:
                stem = f"{run_id:02}-{mode}"
                cmd = command + ["-append", f"supervision={mode}"]
                try:
                    run = subprocess.run(cmd, cwd=stage, capture_output=True, timeout=20)
                except subprocess.TimeoutExpired as exc:
                    (out/f"{stem}.uart").write_bytes(exc.stdout or b"")
                    (out/f"{stem}.stderr").write_bytes(exc.stderr or b"")
                    raise ValueError(f"{stem}: QEMU timeout") from exc
                uart = out/f"{stem}.uart"
                uart.write_bytes(run.stdout)
                (out/f"{stem}.stderr").write_bytes(run.stderr)
                save(out/f"{stem}.run.json", dict(exit_code=run.returncode, argv=cmd, uart_sha256=digest(uart)))
                require(run.returncode == 33, f"{stem}: QEMU exit {run.returncode}; see {uart}")
                report = verify(run.stdout.decode("ascii").splitlines(), mode)
                report.update(run_id=run_id, raw_uart=uart.name, qemu_exit=run.returncode)
                save(out/f"{stem}.json", report)
                reports.append(report)
                print(f"{stem}: verified {len(report['jobs'])} jobs, QEMU exit 33")
        save(out/"results.json", dict(hashes=hashes, runs=reports))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    replay = sub.add_parser("replay", help="decode a raw UART transcript independently of QEMU exit status")
    replay.add_argument("uart", type=Path)
    replay.add_argument("--mode", choices=MODES, required=True)
    run = sub.add_parser("run", help="serial QEMU boots with identical image snapshots")
    for arg in ("kernel", "rust", "c"):
        run.add_argument(arg, type=Path)
    run.add_argument("--firmware-dir", type=Path)
    run.add_argument("--output-dir", type=Path, required=True, help="new directory for raw UARTs and metrics")
    run.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    try:
        if args.action == "run":
            live(args)
        else:
            print(json.dumps(verify(args.uart.read_bytes().decode("ascii").splitlines(), args.mode), indent=2))
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
