"""Reject incomplete or misleading #541 traces using both captured cases."""
from pathlib import Path
import unittest

from x86_ipc_fault_trace import FOOTER
from x86_user_trace import verify_user_trace


class UserTraceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = Path(__file__).resolve().parents[1] / "arch/x86_64"
        cls.cases = {}
        for fault, name in ((False, "user-ipc"), (True, "user-fault")):
            lines = (base / f"{name}.qemu.txt").read_text(encoding="utf-8-sig").splitlines()
            if lines.pop() != FOOTER:
                raise ValueError(f"expected successful QEMU capture for {name}")
            cls.cases[fault] = lines

    def test_real_traces_in_right_profile(self):
        for fault, lines in self.cases.items():
            verify_user_trace(lines, fault=fault)
            with self.assertRaises(ValueError):
                verify_user_trace(lines, fault=not fault)

    def test_exactly_once(self):
        for fault, lines in self.cases.items():
            for i, value in enumerate(lines):
                for replacement in ([], [value, value]):
                    with self.subTest(fault=fault, i=i, count=len(replacement)), self.assertRaises(ValueError):
                        verify_user_trace(lines[:i] + replacement + lines[i + 1:], fault=fault)

    def test_distinct_address_spaces_and_entry_stacks(self):
        for fault, lines in self.cases.items():
            user0 = next(x.split() for x in lines if x.startswith("USER 0 "))
            index = next(i for i, x in enumerate(lines) if x.startswith("USER 1 "))
            for label in ("CR3", "DATA", "KBASE", "FRAME", "RSP0"):
                fields = lines[index].split()
                fields[fields.index(label) + 1] = user0[user0.index(label) + 1]
                with self.subTest(fault=fault, field=label), self.assertRaises(ValueError):
                    verify_user_trace(lines[:index] + [" ".join(fields)] + lines[index + 1:], fault=fault)

    def test_supervisor_origin_rejected(self):
        for fault, lines in self.cases.items():
            supervisor = [line.replace("CS 0000000000000023", "CS 0000000000000008") for line in lines]
            with self.assertRaises(ValueError):
                verify_user_trace(supervisor, fault=fault)

    def test_substituted_fault_or_return_status_rejected(self):
        lines = self.cases[True]
        for before, after in [("PF 1 VA", "PF 0 VA"), ("ERROR 0000000000000005", "ERROR 0000000000000004"),
                              ("VA 0000000000100000", "VA 0000000000400000"),
                              ("ffffffffffffffe0", "0000000000000000")]:
            mutation = [line.replace(before, after) for line in lines]
            self.assertNotEqual(lines, mutation)
            with self.assertRaises(ValueError):
                verify_user_trace(mutation, fault=True)
        rip = int(next(line.split()[-1] for line in lines if line.startswith("PF ")), 16)
        with self.assertRaises(ValueError):
            verify_user_trace(lines, fault=True, fault_site=rip + 1)

    def test_denial_private_data_and_reply_values(self):
        lines = self.cases[False]
        for before, after in [("fffffffffffffff3", "0000000000000000"), ("0000000000000fca", "0000000000000541"),
                              ("000000000000c101", "0000000000005101")]:
            mutation = [line.replace(before, after) for line in lines]
            self.assertNotEqual(lines, mutation)
            with self.assertRaises(ValueError):
                verify_user_trace(mutation, fault=False)
