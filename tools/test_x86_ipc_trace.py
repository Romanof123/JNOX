"""Replay the captured two-task x86 IPC run and reject corrupted evidence."""
from pathlib import Path
import unittest

from check_x86_boot import check_ipc


class IpcTraceTests(unittest.TestCase):
    def setUp(self):
        capture = Path(__file__).resolve().parents[1] / "arch" / "x86_64" / "ipc.qemu.txt"
        self.lines = capture.read_text(encoding="utf-8-sig").splitlines()
        self.assertEqual(self.lines.pop(), "PASS: QEMU exit 33, expected serial sequence")

    def test_recorded_exchange(self):
        self.assertTrue(check_ipc(self.lines))

    def test_every_event_is_required(self):
        for index, line in enumerate(self.lines):
            with self.subTest(missing=line):
                self.assertFalse(check_ipc(self.lines[:index] + self.lines[index + 1:]))

    def test_caller_cannot_resume_before_reply(self):
        line = next(s for s in self.lines if s.startswith("RESPONSE "))
        self.lines.remove(line)
        self.lines.insert(self.lines.index("REPLY 1 1"), line)
        self.assertFalse(check_ipc(self.lines))

    def test_corrupt_words_are_rejected(self):
        for index, line in enumerate(self.lines):
            if line.startswith(("REQUEST ", "RECEIVED ", "RESPONSE ")):
                with self.subTest(corrupted=line):
                    corrupt = self.lines.copy()
                    corrupt[index] = line[:-1] + ("1" if line.endswith("0") else "0")
                    self.assertFalse(check_ipc(corrupt))

    def test_same_stack_region_is_rejected(self):
        first, second = [line for line in self.lines if line.startswith("ENTER ")]
        address = int(first.split()[-1], 16) ^ 8
        self.lines[self.lines.index(second)] = f"ENTER 1 LOCAL {address:016x}"
        self.assertFalse(check_ipc(self.lines))
