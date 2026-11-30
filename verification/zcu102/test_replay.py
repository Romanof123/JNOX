"""Regression tests against the independently captured second-job omission."""
from pathlib import Path
import re
import unittest
from zipfile import ZipFile

from verify import replay


class TestIrqEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with ZipFile(Path(__file__).parent / "evidence/qemu-512.zip") as packet:
            cls.uart = packet.read("independent/instruction-omission/uart.bin")

    def test_original_capture(self):
        event = replay("omission", self.uart)["watchdog"]
        self.assertGreaterEqual(int(event["observed"]), event["tick"])

    def test_missing_watchdog_sample(self):
        modified, count = re.subn(rb"(JNOX POLICY WATCHDOG [^\r\n]*?) observed=\d+", rb"\1", self.uart)
        self.assertEqual(count, 1)
        with self.assertRaisesRegex(ValueError, "missing IRQ handler counter sample"):
            replay("omission", modified)

    def test_wrong_timer_interrupt(self):
        modified, count = re.subn(rb"(JNOX POLICY WATCHDOG [^\r\n]*?) irq=30\b", rb"\1 irq=31", self.uart)
        self.assertEqual(count, 1)
        with self.assertRaisesRegex(ValueError, "unexpected interrupt"):
            replay("omission", modified)


if __name__ == "__main__":
    unittest.main()
