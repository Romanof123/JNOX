"""Replay the ZCU102 UART and bind its task identities to the packaged ELFs."""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from task_policy import APP, HEADER, TASK, function_symbols, parse, require

CASES = ("monitored", "unmonitored", "omission")
COUNTERS = {"RELEASE": "releases", "START": "starts", "COMPLETE": "completes",
            "DEADLINE": "misses", "WATCHDOG": "watchdogs", "FAULT": "faults", "EXIT": "exits"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def policy_for(case):
    path = HERE / "omission.txt" if case == "omission" else ROOT / "examples/native-task-policy/policy.txt"
    specs = parse(path.read_text(encoding="utf-8"), path)
    if case == "unmonitored":
        specs["heavy"].tasks["burn"][1]["watchdog_ms"] = 0
    return specs


def audit_package(case, package):
    m = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
    require((m["board"], m["profile"]) == ("zcu102", "task-policy"), "expected ZCU102 task-policy package")
    kernel = (package / "kernel.elf").read_bytes()
    binary = (package / "policy.bin").read_bytes()
    require(sha(kernel) == m["kernel_elf_sha256"] and sha(binary) == m["policy_sha256"],
            "package digest mismatch")
    require(kernel.count(binary) == 1, "policy must occur once in kernel")
    specs = policy_for(case)
    tasks = sum(len(a.tasks) for a in specs.values())
    require(HEADER.unpack_from(binary) == (b"JNP1", 1, len(specs), tasks), "JNP1 geometry")
    require([app["name"] for app in m["apps"]] == list(specs), "manifest app identities")
    first = 0
    offset = HEADER.size + len(specs) * APP.size + tasks * TASK.size
    digests = {}
    for app_id, ((name, spec), app) in enumerate(zip(specs.items(), m["apps"])):
        start = HEADER.size + APP.size * app_id
        app_name, image_at, size, first_task, count = APP.unpack_from(binary, start)
        require((app_name.rstrip(b"\0").decode(), image_at, first_task, count)
                == (name, offset, first, len(spec.tasks)), "JNP1 app identity or layout")
        image = binary[offset:offset + size]
        require(len(image) == size and len(app["tasks"]) == count and sha(image) == app["elf_sha256"],
                "embedded native ELF digest or task count")
        symbols = function_symbols(image, [specification["symbol"] for _, specification in spec.tasks.values()])
        for slot, (task, (_, spec_task)) in enumerate(spec.tasks.items()):
            symbol, = symbols[spec_task["symbol"].encode()]
            entry = app["tasks"][slot]["entry"]
            require(symbol == entry and entry is not None, "task entry must match its ELF symbol")
            start = HEADER.size + len(specs) * APP.size + (first + slot) * TASK.size
            row = TASK.unpack_from(binary, start)
            require((row[0].rstrip(b"\0").decode(), *row[1:]) ==
                    (task, app_id, slot, entry, spec_task["period_ms"], spec_task["priority"],
                     spec_task["deadline_ms"], spec_task["watchdog_ms"]), "JNP1 task settings")
        digests[name] = sha(image)
        offset += size
        first += count
    require(offset == len(binary), "trailing JNP1 bytes")
    return {"kernel": sha(kernel), "policy": sha(binary), "app_elves": digests,
            "manifest": sha((package / "manifest.json").read_bytes())}


def fields(words):
    pairs = [word.split("=", 1) for word in words]
    require(all(len(pair) == 2 for pair in pairs), "malformed UART field")
    values = dict(pairs)
    require(len(values) == len(pairs), "duplicate UART field")
    return values


def replay(case, raw):
    lines = raw.decode("ascii").splitlines()
    require(raw.endswith(b"\n") and lines.count("JNOX POLICY DONE") == 1
            and lines[-1] == "JNOX POLICY DONE", "missing or duplicate complete policy footer")
    boot = "JNOX ZCU102 BOOT"
    ready = "JNOX ZCU102 READY"
    require(lines.count(boot) == lines.count(ready) == 1 and lines.index(boot) < lines.index(ready),
            "missing or unordered ZCU102 boot and ready records")
    records = [(i, line.split()[2:]) for i, line in enumerate(lines) if line.startswith("JNOX POLICY ")]
    require(records[0][0] > lines.index(ready) and records[0][1][0] == "CLOCK", "policy clock order")
    clock = fields(records[0][1][1:])
    hz = int(clock["hz"])
    epoch = int(clock["epoch"])
    require(hz > 0 and hz % 1000 == 0, "invalid timer frequency")
    specs = {f"{a}.{t}": spec for a, app in policy_for(case).items() for t, (_, spec) in app.tasks.items()}
    groups = defaultdict(list)
    summary = {}
    events = []
    for line_num, (kind, *words) in records[1:-1]:
        require(kind in (*COUNTERS, "SUMMARY"), f"unexpected event {kind}")
        row = fields(words)
        key = f"{row['app']}.{row['task']}"
        require(key in specs and key not in summary, f"unexpected task or event after summary: {key}")
        tick = int(row["tick"])
        require(tick >= epoch, f"event before clock epoch on line {line_num + 1}")
        if kind == "SUMMARY":
            counts = Counter(e["kind"] for e in groups[key])
            require(all(int(row[label]) == counts[event] for event, label in COUNTERS.items()),
                    f"summary disagrees with UART events: {key}")
            summary[key] = {label: int(row[label]) for label in COUNTERS.values()}
            continue
        require(not summary, "task event after summary section began")
        if "observed" in row:
            require(int(row["observed"]) >= tick, "observation predates nominal event")
        if row.get("source") in ("irq_user", "irq_idle"):
            require("observed" in row, "missing IRQ handler counter sample")
            require(row.get("irq") == "30", "unexpected interrupt")
        e = dict(row, kind=kind, key=key, tick=tick, index=len(events))
        groups[key].append(e)
        events.append(e)
    require(set(summary) == set(specs), "incomplete summary set")

    def matching(key, event):
        return [e for e in groups[key] if e["kind"] == event]

    def expect_exit(key, code, completes):
        exit_row, = matching(key, "EXIT")
        require(exit_row.get("source") == "svc" and int(exit_row["status"]) == code
                and summary[key]["faults"] == 0 and summary[key]["completes"] == completes
                and summary[key]["starts"] == summary[key]["releases"] == completes + 1
                and all(e.get("source") == "svc" for e in matching(key, "COMPLETE"))
                and groups[key][-1] == exit_row, f"unexpected native terminal outcome: {key}")
        return exit_row

    heartbeat = expect_exit("heartbeat.beat", 25, 7)
    owner = "pair.omit" if case == "omission" else "heavy.burn"
    if case == "omission":
        sibling = expect_exit("pair.sibling", 28, 7)
    else:
        expect_exit("sensor.sample", 21, 19)
        expect_exit("sensor.observe", 22, 7)
        late = expect_exit("late.batch", 24, 0)
        deadline, = matching("late.batch", "DEADLINE")
        require(deadline["tick"] == epoch + 5 * (hz // 1000) + 1
                and deadline["index"] < late["index"], "late task must survive its deadline")
        self_fault, = matching("fault.report", "FAULT")
        require(self_fault.get("source") == "svc" and self_fault.get("status") == "37"
                and groups["fault.report"][-1] == self_fault, "C self-fault attribution")

    watchdog = None
    if case == "unmonitored":
        expect_exit(owner, 23, 0)
        require(not any(e["kind"] == "WATCHDOG" for e in events), "unexpected watchdog")
    else:
        watchdog, = matching(owner, "WATCHDOG")
        fault, = matching(owner, "FAULT")
        require(watchdog.get("source") == "irq_user" and watchdog.get("irq") == "30"
                and owner == f"{watchdog.get('running_app')}.{watchdog.get('running_task')}"
                and fault.get("reason") == "watchdog" and fault.get("status") == "-110"
                and groups[owner][-2:] == [watchdog, fault] and fault["tick"] == watchdog["tick"],
                "watchdog must stop the running task on PPI30")
        origin = epoch
        if case == "omission":
            completed, = matching(owner, "COMPLETE")
            first, second = matching(owner, "START")
            require(first["index"] < completed["index"] < second["index"] < watchdog["index"]
                    and completed["source"] == "svc", "second-job omission not established")
            require(any(e["index"] > watchdog["index"] for e in matching("pair.sibling", "COMPLETE"))
                    and sibling["index"] > watchdog["index"], "same-app sibling did not continue")
            origin = completed["tick"]
        require(watchdog["tick"] == origin + specs[owner]["watchdog_ms"] * (hz // 1000) + 1
                and heartbeat["index"] > watchdog["index"]
                and any(e["index"] > watchdog["index"] for e in matching("heartbeat.beat", "COMPLETE")),
                "watchdog boundary or continued Rust jobs")

    # A release interrupt alone does not prove a different task ran. Require
    # the newly released higher-priority task to start and issue an EL0 SVC.
    witness = None
    for i, e in enumerate(events):
        if e["kind"] != "RELEASE" or e.get("source") != "irq_user":
            continue
        lower = f"{e.get('running_app')}.{e.get('running_task')}"
        if lower not in specs or specs[lower]["priority"] >= specs[e["key"]]["priority"]:
            continue
        following = [x for x in events[i+1:] if x["kind"] in ("START", "COMPLETE", "EXIT", "FAULT", "WATCHDOG")]
        if (len(following) >= 2 and following[0]["kind"] == "START"
                and following[0]["key"] == following[1]["key"] == e["key"]
                and following[1]["kind"] in ("COMPLETE", "EXIT") and following[1].get("source") == "svc"
                and int(e["observed"]) <= following[0]["tick"] <= following[1]["tick"]):
            witness = dict(lower=lower, higher=e["key"], irq=30, release_tick=e["tick"],
                           observed_tick=int(e["observed"]), start_tick=following[0]["tick"],
                           svc_tick=following[1]["tick"])
            break
    require(witness is not None, "no higher-priority release/dispatch/SVC from a user timer interrupt")
    return {"case": case, "clock": {"epoch": epoch, "hz": hz}, "summary": summary,
            "watchdog": watchdog, "preemption": witness, "uart_sha256": sha(raw)}
