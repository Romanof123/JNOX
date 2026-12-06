"""Check the #544 trace oracle against the retained guest run and corruptions."""
from pathlib import Path
import unittest

from x86_ipc_fault_trace import FOOTER
from x86_ipc_idle_trace import STACK_BYTES, verify_idle_trace


class IdleTraceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[1] / "arch" / "x86_64" / "ipc-idle.qemu.txt"
        cls.lines = path.read_text(encoding="utf-8-sig").splitlines()
        if cls.lines.pop() != FOOTER:
            raise ValueError("expected a successful live QEMU capture")

    def test_captured_trace(self):
        verify_idle_trace(self.lines)

    def test_each_guest_event_is_required_once(self):
        for pos, line in enumerate(self.lines):
            for inserted in ([], [line, line]):
                with self.subTest(pos=pos, count=len(inserted)), self.assertRaises(ValueError):
                    verify_idle_trace(self.lines[:pos] + inserted + self.lines[pos + 1:])

    def test_idle_is_distinct_from_running_server_and_termination(self):
        for old, new in [("RECV 1 IDLE", "EXIT 1 END"), ("IRQ IDLE IDLE", "IRQ 1 1"),
                         ("IRQ IDLE 0", "YIELD 1 0"), ("EXIT 0 1", "EXIT 0 END")]:
            lines = self.lines.copy()
            lines[lines.index(old)] = new
            with self.subTest(event=old), self.assertRaises(ValueError):
                verify_idle_trace(lines)

    def test_each_observed_value_is_checked(self):
        for pos, line in enumerate(self.lines):
            words = line.split()
            if words[0] not in {"BEGIN", "GOT", "PIT", "WAKE", "RETURN", "STACK"}:
                continue
            for field, word in enumerate(words):
                if len(word) != 16:
                    continue
                if words[0] == "STACK" and field == 2:
                    delta = STACK_BYTES  # move local out of its own stack
                elif words[0] == "GOT" and field == 2:
                    delta = int(word, 16)  # invalidate token
                else:
                    delta = 1
                corrupt = f"{int(word, 16) ^ delta:016x}"
                lines = self.lines.copy()
                lines[pos] = " ".join(words[:field] + [corrupt] + words[field + 1:])
                with self.subTest(pos=pos, field=field), self.assertRaises(ValueError):
                    verify_idle_trace(lines)

    def test_idle_must_use_a_different_stack_from_both_tasks(self):
        for entry in (line for line in self.lines if line.startswith("ENTER ")):
            task_addr = entry.split()[-1]
            lines = []
            for line in self.lines:
                if line.startswith("IDLE RSP "):
                    _, _, _, _, rip = line.split()
                    line = f"IDLE RSP {task_addr} RIP {rip}"
                lines.append(line)
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                verify_idle_trace(lines)

    def test_consistently_forged_idle_address_fails_elf_comparison(self):
        frame = next(line for line in self.lines if line.startswith("IDLE RSP ")).split()
        rsp, rip = int(frame[2], 16), int(frame[4], 16)
        base = rsp - rsp % STACK_BYTES
        verify_idle_trace(self.lines, (base, rip))
        for fake in [(base + STACK_BYTES, rip), (base, rip + 1)]:
            with self.subTest(fake=fake), self.assertRaises(ValueError):
                verify_idle_trace(self.lines, fake)
