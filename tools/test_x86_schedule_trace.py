"""Check false-positive boundaries against captured x86 QEMU UART transcripts."""
from pathlib import Path
import unittest

from check_x86_boot import check_schedule


def capture(policy):
    root = Path(__file__).resolve().parents[1] / "arch" / "x86_64"
    lines = (root / f"{policy}.qemu.txt").read_text(encoding="utf-8-sig").splitlines()
    assert lines.pop() == "PASS: QEMU exit 33, expected serial sequence"
    return lines


class ScheduleTraceTests(unittest.TestCase):
    def test_recorded_runs(self):
        for policy in ("fifo", "rr"):
            self.assertTrue(check_schedule(capture(policy), policy))

    def test_fifo_cannot_resume_before_yield(self):
        lines = capture("fifo")
        lines.remove("RESUMED 0")
        lines.insert(lines.index("YIELD 0 1"), "RESUMED 0")
        self.assertFalse(check_schedule(lines, "fifo"))

    def test_rr_requires_hardware_preemption(self):
        lines = capture("rr")
        lines[lines.index("IRQ 0 1")] = "YIELD 0 1"
        self.assertFalse(check_schedule(lines, "rr"))

    def test_shared_stack_is_rejected(self):
        lines = capture("rr")
        first, second = [line for line in lines if line.startswith("ENTER ")]
        lines[lines.index(second)] = first.replace("ENTER 0", "ENTER 1")
        self.assertFalse(check_schedule(lines, "rr"))
