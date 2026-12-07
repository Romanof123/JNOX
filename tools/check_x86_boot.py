"""Boot the x86_64 kernel on a one-vCPU PC and check its serial/exit contract."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

from x86_ipc_fault_trace import verify_fault_trace
from x86_ipc_idle_trace import verify_idle_trace, idle_symbols
from x86_native_trace import elf_entry, verify_native_trace
from x86_user_trace import fault_instruction, verify_user_trace


EXPECTED = [
    "JNOX x86_64 LONG MODE",
    "IRQ0 FIFO=0 RR=1",
    "IRQ0 FIFO=0 RR=0",
    "IRQ0 FIFO=0 RR=1",
    "JNOX x86_64 READY",
]


def check_schedule(lines, policy):
    """Replay serial dispatches independently of the kernel's ready queue."""
    if lines[:2] != [EXPECTED[0], "POLICY " + policy.upper()] or lines[-1:] != [EXPECTED[-1]]:
        return False
    owner = 0
    live = {0, 1}
    stacks = {}
    resumed = set()
    interrupts = [0, 0]
    rotations = set()
    yields = 0
    for line in lines[2:-1]:
        enter = re.fullmatch(r"ENTER ([01]) LOCAL ([0-9a-f]{16})", line)
        if enter:
            task = int(enter[1])
            stack = int(enter[2], 16) // 16384
            if task != owner or task in stacks or not stack or stack in stacks.values():
                return False
            stacks[task] = stack
            continue
        resume = re.fullmatch(r"RESUMED ([01])", line)
        if resume:
            task = int(resume[1])
            if task != owner or task not in stacks or task in resumed or interrupts[task] == 0:
                return False
            if policy == "fifo" and task == 0 and 1 in live:
                return False
            if policy == "rr" and rotations != {(0, 1), (1, 0)}:
                return False
            resumed.add(task)
            continue
        event = re.fullmatch(r"(IRQ|YIELD|EXIT) ([01]) ([01]|END)", line)
        if not event or int(event[2]) != owner or owner not in stacks:
            return False
        if owner in resumed and event[1] != "EXIT":
            return False
        peer = 1 - owner
        expected = owner
        if event[1] == "IRQ":
            interrupts[owner] += 1
            if policy == "rr" and peer in live:
                expected = peer
                rotations.add((owner, peer))
        elif event[1] == "YIELD":
            if policy != "fifo" or owner != 0 or interrupts[0] < 2 or peer not in live:
                return False
            yields += 1
            expected = peer
        else:
            if owner not in resumed:
                return False
            live.remove(owner)
            expected = peer if peer in live else None
        if event[3] != ("END" if expected is None else str(expected)):
            return False
        owner = expected
    if live or resumed != {0, 1}:
        return False
    return yields == 1 if policy == "fifo" else rotations == {(0, 1), (1, 0)}


def check_ipc(lines):
    """Check both receive orders and both payloads from this two-task workload."""
    expected = [
        EXPECTED[0], "POLICY FIFO", "IPC SYNC",
        "ENTER 0", "REQUEST 0000000011223344", "CALL 0 1",
        "ENTER 1", "RECV 1 1", "RECEIVED 0000000011223344", "REPLY 1 1",
        "RECV 1 0", "RESPONSE 135799fb62002ce0",
        "REQUEST aabbccdd00112233", "CALL 0 1", "RECEIVED aabbccdd00112233",
        "REPLY 1 1", "EXIT 1 0", "RESPONSE 6acc3bdd002ed9b7",
        "EXIT 0 END", EXPECTED[-1],
    ]
    events = []
    stack_regions = set()
    for line in lines:
        entry = re.fullmatch(r"(ENTER [01]) LOCAL ([0-9a-f]{16})", line)
        if entry:
            address = int(entry[2], 16)
            if not 0x100000 <= address < 0x200000:
                return False
            stack_regions.add(address // 16384)
            events.append(entry[1])
        else:
            events.append(line)
    return len(stack_regions) == 2 and events == expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kernel", type=Path, help="linked x86_64 kernel ELF")
    parser.add_argument("--firmware-dir", type=Path, help="QEMU firmware search directory")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--policy", choices=("fifo", "rr"), help="verify actual fixed-profile task execution")
    mode.add_argument("--ipc", action="store_true", help="verify two synchronous request/reply exchanges")
    mode.add_argument("--ipc-faults", action="store_true",
                      help="verify timeout, stale reply rejection, recovery and peer loss")
    mode.add_argument("--ipc-idle", action="store_true",
                      help="verify idle IRQs wake a caller when both tasks block")
    mode.add_argument("--user-ipc", action="store_true", help="verify IPC between ring-3 processes")
    mode.add_argument("--user-fault", action="store_true", help="verify a user fault and surviving IPC caller")
    mode.add_argument("--native-apps", nargs=2, type=Path, metavar=("RUST_ELF", "C_ELF"),
                      help="boot two external Multiboot modules and check their native app lifecycles")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        image = Path(directory) / "multiboot.elf"
        subprocess.run(["objcopy", "-O", "elf32-i386", args.kernel, image], check=True)
        command = ["qemu-system-x86_64", "-machine", "pc,accel=tcg", "-cpu", "qemu64",
                   "-smp", "1", "-m", "64M", "-nodefaults", "-display", "none", "-serial",
                   "stdio", "-monitor", "none", "-no-reboot", "-device",
                   "isa-debug-exit,iobase=0xf4,iosize=0x04", "-kernel", str(image)]
        if args.firmware_dir:
            command.extend(["-L", str(args.firmware_dir)])
        if args.native_apps:
            apps = [p.resolve() for p in args.native_apps]
            try:
                entries = [elf_entry(app) for app in apps]
            except (OSError, ValueError) as exc:
                parser.error(str(exc))
            # Multiboot uses commas between modules and spaces before module arguments.
            if any("," in str(p) or any(ch.isspace() for ch in str(p)) for p in apps):
                parser.error("Multiboot module paths must be free of commas and whitespace")
            command.extend(["-initrd", ",".join(map(str, apps))])
        run = subprocess.run(command, capture_output=True, timeout=15, text=True)
        lines = run.stdout.splitlines()
        if args.native_apps or args.user_ipc or args.user_fault or args.ipc_faults or args.ipc_idle:
            try:
                if args.native_apps:
                    verify_native_trace(lines, entries)
                elif args.user_ipc or args.user_fault:
                    site = fault_instruction(args.kernel) if args.user_fault else None
                    verify_user_trace(lines, fault=args.user_fault, fault_site=site)
                elif args.ipc_idle:
                    verify_idle_trace(lines, idle_symbols(args.kernel))
                else:
                    verify_fault_trace(lines)
            except ValueError as exc:
                raise SystemExit(f"QEMU exit {run.returncode}, {exc}\n{run.stdout}{run.stderr}") from exc
            valid = True
        elif args.ipc:
            valid = check_ipc(lines)
        elif args.policy:
            valid = check_schedule(lines, args.policy)
        else:
            valid = lines == EXPECTED
        if run.returncode != 33 or not valid:
            raise SystemExit(f"QEMU exit {run.returncode}\n{run.stdout}{run.stderr}")
        print(run.stdout, end="")
        print("PASS: QEMU exit 33, expected serial sequence")


if __name__ == "__main__":
    main()
