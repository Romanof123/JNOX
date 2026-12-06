"""Replay the all-tasks-blocked x86 IPC workload (#544)."""
import argparse
from pathlib import Path
import re
import subprocess

from x86_ipc_fault_trace import FOOTER, MASK


STACK_BYTES = 16384
WORD = r"([0-9a-f]{16})"


def idle_symbols(kernel):
    listing = subprocess.run(["nm", "-n", str(kernel)], check=True,
                             capture_output=True, text=True).stdout
    addresses = {}
    for line in listing.splitlines():
        fields = line.split()
        if len(fields) == 3 and fields[2] in {"x86_idle_stack", "x86_idle_woke"}:
            addresses[fields[2]] = int(fields[0], 16)
    if len(addresses) != 2 or addresses["x86_idle_stack"] % STACK_BYTES:
        raise ValueError("missing idle stack/return symbol or misaligned idle stack")
    return addresses["x86_idle_stack"], addresses["x86_idle_woke"]


def verify_idle_trace(lines, symbols=None):
    """Require two timeouts on idle IRQs, two fresh replies and both normal exits."""
    stream = iter(enumerate(lines, 1))
    tick = 0
    task_regions = {}
    idle_frame = None
    last_token = 0

    def match(pattern):
        number, line = next(stream, (len(lines) + 1, "<end of trace>"))
        found = re.fullmatch(pattern, line)
        if found is None:
            raise ValueError(f"line {number}: expected {pattern!r}, got {line!r}")
        return tuple(int(value, 16) for value in found.groups())

    def exact(label, *values):
        match(label + "".join(f" {value & MASK:016x}" for value in values))

    def region(address):
        if not 0x100000 <= address < 0x200000:
            raise ValueError(f"address {address:#x} outside bootstrap mapping")
        return address // STACK_BYTES

    def enter(task):
        address, = match(f"ENTER {task} LOCAL " + WORD)
        slot = region(address)
        if slot in task_regions.values():
            raise ValueError("task stack regions overlap")
        task_regions[task] = slot

    def got(request):
        nonlocal last_token
        token, = match(f"GOT {request:016x} " + WORD + f" {tick:016x}")
        if token <= last_token:
            raise ValueError("expected a fresh request token")
        last_token = token

    def idle_irq():
        nonlocal tick, idle_frame
        rsp, rip = match("IDLE RSP " + WORD + " RIP " + WORD)
        if region(rsp) in task_regions.values() or not 0x100000 <= rip < 0x200000:
            raise ValueError("interrupted context is outside the expected idle region")
        if symbols is not None:
            base, woke = symbols
            if not base <= rsp < base + STACK_BYTES or rip != woke:
                raise ValueError("idle IRQ did not interrupt the linked idle stack and HLT site")
        if idle_frame is not None and (rsp, rip) != idle_frame:
            raise ValueError("idle stack pointer or return site changed")
        idle_frame = rsp, rip
        tick += 1
        exact("PIT TICK", tick)

    def wake(task, status):
        match(f"WAKE {task} STATUS {status & MASK:016x} TICK {tick:016x}")

    exact("JNOX x86_64 LONG MODE")
    exact("POLICY FIFO")
    exact("IPC IDLE")
    enter(0)
    for withheld, fresh in [(0x201, 0x202), (0x203, 0x204)]:
        deadline = tick + 3
        exact("BEGIN", withheld, deadline, tick)
        exact("CALL 0 1")
        if withheld == 0x201:
            enter(1)
        exact("RECV 1 1")
        got(withheld)
        exact("RECV 1 IDLE")
        while tick < deadline:
            idle_irq()
            if tick < deadline:
                exact("IRQ IDLE IDLE")
        wake(0, -110)
        exact("IRQ IDLE 0")
        exact("RETURN", withheld, -110, 0, tick)

        exact("BEGIN", fresh, tick + 8, tick)
        wake(1, 0)
        exact("CALL 0 1")
        got(fresh)
        wake(0, 0)
        exact("REPLY 1 0")
        reply = ((fresh << 13) | (fresh >> 51)) ^ 0x13579bdf2468ace0
        exact("RETURN", fresh, 0, reply, tick)
    for task, destination in [(0, "1"), (1, "END")]:
        cookie = 0x5440000000000000 | task
        address, = match(f"STACK {task:016x} " + WORD + f" {cookie:016x} {tick:016x}")
        if region(address) != task_regions[task]:
            raise ValueError("resumed task observed its cookie outside its entry stack")
        exact(f"EXIT {task} {destination}")
    exact("JNOX x86_64 READY")
    if next(stream, None) is not None:
        raise ValueError("unexpected data after the final guest marker")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--kernel", type=Path, help="also validate idle RSP/RIP against this ELF")
    args = parser.parse_args()
    lines = args.capture.read_text(encoding="utf-8-sig").splitlines()
    if lines[-1:] == [FOOTER]:
        lines.pop()
    try:
        verify_idle_trace(lines, idle_symbols(args.kernel) if args.kernel else None)
    except ValueError as exc:
        parser.exit(1, f"IPC idle replay failed: {exc}\n")
    print("PASS: two idle timeouts, fresh replies and both exits"
          + ("; linked idle stack and HLT site verified" if args.kernel else ""))
