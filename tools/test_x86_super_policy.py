import unittest

from x86_super_policy import compile_policy


SOURCE = """version 1
app c c.elf
app rust rust.elf
task c worker _start 160 7 18 off
task rust client _start 80 8 64 off
on-missing rust client off
on-missing c worker isolate 25
"""


class X86SuperPolicyTests(unittest.TestCase):
    def test_little_endian_slots_are_bound_to_names(self):
        expected = bytes.fromhex(
            "58535031 0100 0200 "
            "72757374 08 00 0000 50000000 40000000 00000000 "
            "63000000 07 01 0000 a0000000 12000000 19000000")
        self.assertEqual(compile_policy(SOURCE, "policy.txt"), expected)
        for ms in (18, 159):
            self.assertEqual(compile_policy(SOURCE.replace("isolate 25", f"isolate {ms}"),
                                            "policy.txt")[-4:], ms.to_bytes(4, "little"))

    def test_independent_deadline_actions(self):
        for action, digit in (("off", 0), ("report", 1), ("isolate", 2)):
            source = SOURCE + f"on-deadline c worker {action}\n"
            image = compile_policy(source, "policy.txt")
            self.assertEqual(image[:6], b"XSP2\x02\0")
            self.assertEqual(image[34], digit)
            self.assertEqual(image[14], 0)  # Rust retains its legacy off default.
            self.assertEqual(image[-4:], (25).to_bytes(4, "little"))
            for extra in ("on-deadline c worker report", "on-deadline c absent off",
                          "on-deadline rust client ignore"):
                with self.assertRaises(ValueError):
                    compile_policy(source + extra, "policy.txt")

    def test_bad_source_cannot_create_partial_policy(self):
        for before, after in (
                ("version 1", "on-missing c worker isolate 25\nversion 1"),
                ("c c.elf", "c rust.elf"), ("rust rust.elf", "third third.elf"),
                ("_start", "elsewhere"), ("18 off", "18 25"),
                ("on-missing rust client off", ""), ("c worker isolate", "c missing isolate"),
                ("isolate 25", "off 25"), ("isolate 25", "isolate 17"),
                ("isolate 25", "isolate 160"), ("isolate 25", "isolate 4294967296"),
                ("isolate 25", "isolate 25\non-missing c worker off"),
                ("isolate 25", "isolate 25\non-missing other unknown off"),
                ("18 off", "18 off\ntask c second _start 100 1 50 off")):
            with self.subTest(before=before, after=after):
                with self.assertRaises(ValueError):
                    compile_policy(SOURCE.replace(before, after), "policy.txt")
