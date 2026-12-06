"""Use a real guest capture as the baseline for IPC failure-path replay."""
from pathlib import Path
import unittest

from x86_ipc_fault_trace import FOOTER, verify_fault_trace


class FaultTraceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        capture = Path(__file__).resolve().parents[1] / "arch" / "x86_64" / "ipc-faults.qemu.txt"
        cls.trace = capture.read_text(encoding="utf-8-sig").splitlines()
        if cls.trace.pop() != FOOTER:
            raise ValueError("baseline capture must include the live QEMU runner's result")

    def test_capture(self):
        verify_fault_trace(self.trace)

    def test_each_event_required_exactly_once(self):
        for index, event in enumerate(self.trace):
            for replacement in ([], [event, event]):
                with self.subTest(event=event, count=len(replacement)), self.assertRaises(ValueError):
                    verify_fault_trace(self.trace[:index] + replacement + self.trace[index + 1:])

    def test_corrupt_observations(self):
        # Change recorded evidence independently of task code, including the
        # late token, timeout status, deadlines, returned words and exit cause.
        for index, event in enumerate(self.trace):
            words = event.split()
            if words[0] not in ("BEGIN", "GOT", "RETURN", "PIT", "WAKE", "STALE", "DROP"):
                continue
            for pos, word in enumerate(words):
                if len(word) != 16:
                    continue
                if words[0] == "BEGIN" and pos == 2:
                    # Only the timeout boundary must coincide with the IRQ.
                    # For the other calls, reject an already expired deadline.
                    corrupt = words[3] if words[1] != "0000000000000102" else f"{int(word,16)+1:016x}"
                elif words[0] == "GOT" and pos == 2:
                    corrupt = "0000000000000000"
                else:
                    corrupt = f"{int(word, 16) ^ 1:016x}"
                bad = self.trace.copy()
                bad[index] = " ".join(words[:pos] + [corrupt] + words[pos + 1:])
                with self.subTest(event=event, field=pos), self.assertRaises(ValueError):
                    verify_fault_trace(bad)

    def test_irq_must_dispatch_caller_and_peer_death_must_follow_exit_path(self):
        for original, new in [("IRQ 1 0", "YIELD 1 0"), ("EXIT 1 0", "REPLY 1 0")]:
            bad = self.trace.copy()
            bad[bad.index(original)] = new
            with self.subTest(original=original), self.assertRaises(ValueError):
                verify_fault_trace(bad)

    def test_late_reply_must_follow_timeout_return(self):
        bad = self.trace.copy()
        stale = next(s for s in bad if s.startswith("STALE "))
        bad.remove(stale)
        bad.insert(bad.index("IRQ 1 0"), stale)
        with self.assertRaises(ValueError):
            verify_fault_trace(bad)

    def test_task_stacks_must_be_distinct(self):
        bad = self.trace.copy()
        first, second = [s for s in bad if s.startswith("ENTER ")]
        bad[bad.index(second)] = first.replace("ENTER 0", "ENTER 1")
        with self.assertRaises(ValueError):
            verify_fault_trace(bad)
