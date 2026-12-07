"""Compile a v1 task policy with x86 per-release completion fault actions."""
import argparse
from pathlib import Path
import shlex
from struct import Struct

from task_policy import U32, integer, parse, require


# Wire format is shared with arch/x86_64/super_policy.rs. Each field is LE.
HEADER = Struct("<4sHH")
ROW = Struct("<4sBBHIII")  # app tag, priority, action, reserved, period/deadline/fault in ms
APPS = ("rust", "c")


def compile_policy(source, path):
    base = []
    actions = {}
    saw_version = False
    for line, raw in enumerate(source.splitlines(), 1):
        try:
            words = shlex.split(raw, comments=True, posix=True)
            if words[:1] != ["on-missing"]:
                base.append(raw)
                if words == ["version", "1"]:
                    saw_version = True
                continue
            require(saw_version, "expected version 1 before on-missing")
            require(len(words) >= 4, "expected on-missing APP TASK ACTION")
            key = tuple(words[1:3])
            require(key not in actions, "duplicate on-missing action")
            if words[3:] == ["off"]:
                fault_ms = None
            elif len(words) == 5 and words[3] == "isolate":
                fault_ms = integer(words[4], U32)
            else:
                raise ValueError("expected off or isolate FAULT_MS")
            actions[key] = fault_ms
            base.append("")  # Retain original line numbers for the v1 parser.
        except ValueError as exc:
            raise ValueError(f"{path}:{line}: {exc}") from exc
    apps = parse("\n".join(base), path)
    require(set(apps) == set(APPS), "expected the two apps rust and c")

    image = bytearray(HEADER.pack(b"XSP1", 1, len(APPS)))
    for name in APPS:
        app = apps[name]
        require(app.path == f"{name}.elf", f"{name}: unexpected ELF module")
        require(len(app.tasks) == 1, f"{name}: expected one task")
        task_name, (_, task) = next(iter(app.tasks.items()))
        require(task["symbol"] == "_start", f"{name}: task must use the ELF entry _start")
        require(task["watchdog_ms"] == 0, f"{name}: continuous v1 watchdog must be off")
        key = (name, task_name)
        require(key in actions, f"{name}.{task_name}: missing on-missing action")
        fault_ms = actions.pop(key)
        period, deadline = task["period_ms"], task["deadline_ms"]
        if fault_ms is not None:
            require(deadline <= fault_ms < period,
                    f"{name}.{task_name}: require deadline <= fault < period")
        image.extend(ROW.pack(name.encode("ascii"), task["priority"], int(fault_ms is not None),
                              0, period, deadline, fault_ms or 0))
    require(not actions, "on-missing references an unknown app/task")
    return bytes(image)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        require(args.source.resolve() != args.output.resolve(), "source and output must differ")
        image = compile_policy(args.source.read_text(encoding="utf-8"), args.source)
        args.output.write_bytes(image)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
