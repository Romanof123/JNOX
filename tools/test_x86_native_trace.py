"""Negative controls for the external-ELF lifecycle UART oracle."""
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import check_x86_boot
from x86_native_trace import elf_entry, verify_native_trace


ENTRIES = (0x400013, 0x400020)
LINES = ["JNOX x86_64 LONG MODE", "NATIVE APPS"]
for generation in (1, 2):
    for slot, status, root, data in ((0, 0x30, 0x120000, 0x125000), (1, 0x40, 0x130000, 0x135000)):
        LINES.extend([
            f"LOAD {slot} ROUND {generation:016x} ENTRY {ENTRIES[slot]:016x} CR3 {root:016x} DATA {data:016x}",
            f"EXIT {slot} CS 0000000000000023 CODE {status + generation:016x}",
            f"WAIT {slot} CODE {status + generation:016x}",
            f"FREE {slot}",
        ])
LINES.append("JNOX x86_64 READY")


def header(entry):
    data = bytearray(64)
    data[:7] = b"\x7fELF\x02\x01\x01"
    struct.pack_into("<HHIQ", data, 16, 2, 62, 1, entry)
    return data


class NativeTraceTests(unittest.TestCase):
    def test_exactly_once_and_in_order(self):
        verify_native_trace(LINES, ENTRIES)
        for i, line in enumerate(LINES):
            for replacement in ([], [line, line]):
                with self.subTest(i=i, replacement=replacement), self.assertRaises(ValueError):
                    verify_native_trace(LINES[:i] + replacement + LINES[i + 1:], ENTRIES)
        with self.assertRaises(ValueError):
            verify_native_trace(LINES[:6] + LINES[10:14] + LINES[6:10] + LINES[14:], ENTRIES)

    def test_generation_elf_permissions_pages_and_exit(self):
        for i, before, after in (
            (2, "400013", "400020"), (3, "0023", "0008"), (3, "0031", "0041"),
            (2, "125000", "120000"), (2, "120000", "120001"), (2, "125000", "205000"),
            (6, "130000", "120000"), (6, "135000", "125000"), (6, "135000", "120000"),
            (10, "ROUND 0000000000000002", "ROUND 0000000000000001"), (10, "125000", "126000"),
            (15, "0042", "0041"), (4, "0031", "0032"), (16, "WAIT 1", "WAIT 0"),
        ):
            changed = LINES.copy()
            changed[i] = changed[i].replace(before, after)
            self.assertNotEqual(changed, LINES)
            with self.subTest(i=i, before=before), self.assertRaises(ValueError):
                verify_native_trace(changed, ENTRIES)

    def test_elf_identity_and_entry_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "app.elf"
            for i, value in ((0, 0), (4, 1), (5, 2), (16, 3), (18, 183)):
                data = header(ENTRIES[0])
                data[i] = value
                app.write_bytes(data)
                with self.subTest(offset=i), self.assertRaises(ValueError):
                    elf_entry(app)
            for data in (header(0x401000), header(0x3fffff), header(ENTRIES[0])[:-1]):
                app.write_bytes(data)
                with self.assertRaises(ValueError):
                    elf_entry(app)

    def test_runner_rejects_wrong_qemu_exit_even_with_complete_uart(self):
        with tempfile.TemporaryDirectory() as tmp:
            apps = [Path(tmp) / name for name in ("rust.elf", "c.elf")]
            for app, entry in zip(apps, ENTRIES):
                app.write_bytes(header(entry))
            bad_exit = subprocess.CompletedProcess([], 35, "\n".join(LINES), "")
            with patch("sys.argv", ["runner", "kernel.elf", "--native-apps", *map(str, apps)]), \
                 patch("check_x86_boot.subprocess.run", side_effect=[None, bad_exit]) as run, \
                 self.assertRaisesRegex(SystemExit, "QEMU exit 35"):
                check_x86_boot.main()
            command = run.call_args.args[0]
            self.assertEqual(command[command.index("-initrd") + 1], ",".join(str(app.resolve()) for app in apps))
