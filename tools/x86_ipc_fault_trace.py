"""Replay UART evidence for the two-task x86-64 IPC fault workload (#540)."""
import argparse
from pathlib import Path
import re


MASK = (1 << 64) - 1
FOOTER = "PASS: QEMU exit 33, expected serial sequence"


def verify_fault_trace(lines):
    """Raise ValueError on missing, reordered, duplicated or inconsistent evidence."""
    stream = iter(enumerate(lines, 1))
    tick = 0
    last_token = 0

    def match(pattern):
        number, line = next(stream, (len(lines) + 1, "<end of trace>"))
        found = re.fullmatch(pattern, line)
        if not found:
            raise ValueError(f"line {number}: expected {pattern!r}, observed {line!r}")
        return found

    def fields(label, count):
        found = match(label + r" ([0-9a-f]{16})" * count)
        return tuple(int(word, 16) for word in found.groups())

    def exact(label, *values):
        match(label + "".join(f" {value & MASK:016x}" for value in values))

    def enter(task):
        address, = fields(f"ENTER {task} LOCAL", 1)
        if not 0x100000 <= address < 0x200000:
            raise ValueError("task local outside the linked kernel region")
        return address // 16384

    def begin(request):
        word, deadline, start = fields("BEGIN", 3)
        if (word, start) != (request, tick) or not start < deadline < MASK:
            raise ValueError(f"invalid finite call at tick {tick}: {word}, {deadline}, {start}")
        match("CALL 0 1")
        return deadline

    def receive(request):
        nonlocal last_token
        match("RECV 1 1")
        word, token, observed = fields("GOT", 3)
        if (word, observed) != (request, tick) or token <= last_token:
            raise ValueError("server received the wrong word, tick or token")
        last_token = token
        return token

    def wake(status):
        match(f"WAKE 0 STATUS {status & MASK:016x} TICK {tick:016x}")

    def timely_reply(request, deadline):
        if tick >= deadline:
            raise ValueError("reply arrived after deadline")
        wake(0)
        match("REPLY 1 0")
        reply = ((request << 13) | (request >> 51)) ^ 0x13579bdf2468ace0
        exact("RETURN", request, 0, reply, tick)

    def pit():
        nonlocal tick
        tick += 1
        exact("PIT TICK", tick)

    match("JNOX x86_64 LONG MODE")
    match("POLICY FIFO")
    match("IPC FAULTS")
    caller_stack = enter(0)
    deadline = begin(0x101)
    if enter(1) == caller_stack:
        raise ValueError("both task locals are in the same stack region")
    receive(0x101)
    timely_reply(0x101, deadline)

    deadline = begin(0x102)
    expired_token = receive(0x102)
    while tick < deadline:
        pit()
        if tick < deadline:
            match("IRQ 1 1")
    wake(-110)
    match("IRQ 1 0")
    exact("RETURN", 0x102, -110, 0, tick)

    fresh_deadline = begin(0x103)
    pit()  # Server waited another delivered interrupt before using the stale token.
    match("IRQ 1 1")
    match("REPLY 1 1")
    exact("STALE", expired_token, -116, tick)
    receive(0x103)
    timely_reply(0x103, fresh_deadline)

    begin(0x104)
    held_token = receive(0x104)
    exact("DROP", held_token, tick)
    wake(-32)
    match("EXIT 1 0")
    exact("RETURN", 0x104, -32, 0, tick)
    match("EXIT 0 END")
    match("JNOX x86_64 READY")
    if next(stream, None) is not None:
        raise ValueError("unexpected data after the final guest marker")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, help="UART log, optionally followed by the runner result")
    lines = parser.parse_args().capture.read_text(encoding="utf-8-sig").splitlines()
    if lines[-1:] == [FOOTER]:
        lines.pop()
    try:
        verify_fault_trace(lines)
    except ValueError as exc:
        parser.exit(1, f"IPC fault replay failed: {exc}\n")
    print("PASS: recorded IRQ, timeout, stale token, fresh reply and peer exit")
