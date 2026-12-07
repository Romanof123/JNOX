"""Replay x86 ring-3 IPC and fault-containment UART evidence for #541."""
import argparse
from pathlib import Path
import re
import subprocess

from x86_ipc_fault_trace import FOOTER, MASK


WORD = r"([0-9a-f]{16})"
PAGE = 4096
KSTACK = 16384
USER_CODE = 0x400000
USER_DATA = USER_CODE + PAGE
CALL, RECEIVE, REPLY, EXIT, CHECK = 21, 22, 23, 0x100, 0x101


def fault_instruction(kernel):
    """Locate the expected user instruction by offset in the server's copied text."""
    symbols = {}
    listing = subprocess.run(["nm", "-n", str(kernel)], capture_output=True, text=True, check=True)
    for line in listing.stdout.splitlines():
        fields = line.split()
        if len(fields) == 3 and fields[2] in ("user_server_begin", "user_server_end", "user_protected_read"):
            symbols[fields[2]] = int(fields[0], 16)
    if len(symbols) != 3:
        raise ValueError("fault workload is missing its server text or fault instruction symbols")
    start, end = symbols["user_server_begin"], symbols["user_server_end"]
    probe = symbols["user_protected_read"]
    if not start <= probe < end <= start + PAGE:
        raise ValueError("fault instruction outside server code page")
    return USER_CODE + probe - start


def verify_user_trace(lines, *, fault, fault_site=None):
    stream = iter(enumerate(lines, 1))
    reserved_pages = set()

    def match(pattern):
        line_number, line = next(stream, (len(lines) + 1, "<end>"))
        found = re.fullmatch(pattern, line)
        if not found:
            raise ValueError(f"line {line_number}: expected {pattern!r}, observed {line!r}")
        return tuple(int(word, 16) for word in found.groups())

    def word(value):
        return WORD if value is None else f"{value & MASK:016x}"

    def identity(pid):
        cr3, data, base, rsp0, frame, user_sp = match(
            f"USER {pid} CS {word(0x23)} SS {word(0x1b)} CR3 {WORD} DATA {WORD} "
            f"KBASE {WORD} RSP0 {WORD} FRAME {WORD} URSP {WORD}")
        if cr3 % PAGE or data % PAGE or base % KSTACK:
            raise ValueError("unaligned page table, data page or kernel stack")
        pages = [cr3, data, *range(base, base + KSTACK, PAGE)]
        if any(not 0x100000 <= p < 0x200000 for p in pages):
            raise ValueError("physical page outside the bootstrap kernel mapping")
        if len(set(pages)) != len(pages) or reserved_pages.intersection(pages):
            raise ValueError("address-space root, writable page or kernel stack aliases")
        reserved_pages.update(pages)
        if rsp0 != base + KSTACK or frame != rsp0 - 168:
            raise ValueError("first syscall frame is not on this process's kernel entry stack")
        if not USER_DATA <= user_sp <= USER_DATA + PAGE:
            raise ValueError("ring-3 stack pointer outside the process's private page")

    def syscall(pid, op, a=None, b=None):
        match(f"SYS {pid} OP {word(op)} A {word(a)} B {word(b)}")

    def done(pid, status, a, b):
        return match(f"DONE {pid} STATUS {word(status)} A {word(a)} B {word(b)}")

    def run(old, new):
        match(f"RUN {old} {new}")

    def checkpoint(pid, event, value):
        syscall(pid, CHECK, event, value)
        match(f"CHECK {pid} EVENT {word(event)} VALUE {word(value)}")
        run(pid, pid)

    def enter(pid, sentinel):
        identity(pid)
        checkpoint(pid, 1, 3)  # guest read-back of actual CS privilege bits
        checkpoint(pid, 2, sentinel)

    match("JNOX x86_64 LONG MODE")
    match("USER FAULT" if fault else "USER IPC")
    enter(0, 0xc100)
    syscall(0, CALL, 1, 0x541)
    run(0, 1)
    enter(1, 0x5100)
    if not fault:
        syscall(1, CALL, 0, 0x541)
        done(1, -13, 0, 0)
        run(1, 1)
        checkpoint(1, 3, -13)
    syscall(1, RECEIVE, 0, 0)
    token, = done(1, 0, None, 0x541)
    if token == 0:
        raise ValueError("received an invalid reply token")
    run(1, 1)
    checkpoint(1, 4, 0x541)
    if fault:
        rip, = match(f"PF 1 VA {word(0x100000)} ERROR {word(5)} RIP {WORD}")
        if not USER_CODE <= rip < USER_CODE + PAGE or (fault_site is not None and rip != fault_site):
            raise ValueError("faulting instruction is not at the expected user probe")
        done(0, -32, 0, 0)
    else:
        syscall(1, REPLY, token, 0xfca)
        done(1, 0, 0, 0)
        done(0, 0, 0xfca, 0)
    run(1, 0)
    checkpoint(0, 5, -32 if fault else 0)
    if not fault:
        checkpoint(0, 6, 0xfca)
    checkpoint(0, 7, 0xc101)
    syscall(0, EXIT, 0, 0)
    if fault:
        run(0, "END")
    else:
        run(0, 1)
        checkpoint(1, 7, 0x5101)
        syscall(1, EXIT, 0, 0)
        run(1, "END")
    match("JNOX x86_64 READY")
    if next(stream, None) is not None:
        raise ValueError("unexpected events after guest completion")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--fault", action="store_true", help="expect the fault-containment case")
    parser.add_argument("--kernel", type=Path, help="pin the expected fault instruction to this ELF")
    args = parser.parse_args()
    lines = args.capture.read_text(encoding="utf-8-sig").splitlines()
    if lines[-1:] == [FOOTER]:
        lines.pop()
    try:
        site = fault_instruction(args.kernel) if args.kernel and args.fault else None
        verify_user_trace(lines, fault=args.fault, fault_site=site)
    except ValueError as exc:
        parser.exit(1, f"user-mode replay failed: {exc}\n")
    print("PASS: ring-3 protection fault and survivor progress" if args.fault
          else "PASS: ring-3 IPC and endpoint denial")
