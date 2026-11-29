"""Regression controls for the external standard-media whole-image oracle."""
from pathlib import Path
import tempfile
import unittest

from verify_writes import check_writer, disk_oracle, same_image


class OverwriteOracle(unittest.TestCase):
    def test_only_the_two_mapped_physical_sectors_are_modified(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            before = root / "original"
            expected = root / "expected"
            left, right, guard = b"A" * 512, b"B" * 512, b"!" * 512
            # Deliberately put the second logical sector BEFORE the first in
            # the image, apart from it, and preserve two neighboring sentinels.
            before.write_bytes(guard + right + guard + left)
            patch = bytes(range(43))
            self.assertEqual(disk_oracle(before, expected, left + right, patch), [3, 1])
            self.assertEqual(expected.read_bytes(), guard + patch[3:] + right[40:] + guard + left[:509] + patch[:3])
            self.assertEqual(before.read_bytes(), guard + right + guard + left)
            with self.assertRaises(ValueError):
                same_image(before, expected)

    def test_ambiguous_or_missing_mapping_cannot_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a, b = b"A" * 512, b"B" * 512
            for i, blob in enumerate((a + b + a, a + a, b"x" + a + b)):
                src = root / str(i)
                src.write_bytes(blob)
                with self.assertRaises(ValueError):
                    disk_oracle(src, root / ("expected" + str(i)), a + b, bytes(range(43)))

    def test_unacknowledged_flush_must_quarantine_the_session(self):
        rows = ["MEDIA RAW -13", "MEDIA FLUSHERR -5", "MEDIA QUARANTINE -5 -5", "MEDIA COMPLETE 120"]
        check_writer(rows, "flusherr", bytes(range(43)))
        for broken in (rows[:-1], rows[:2] + rows[3:], [*rows[:1], "MEDIA WRITE 509 43", *rows[1:]]):
            with self.assertRaises(ValueError):
                check_writer(broken, "flusherr", bytes(range(43)))

    def test_dos_writer_must_exercise_protected_file(self):
        patch = bytes(range(43))
        rows = ["MEDIA RAW -13", "MEDIA WRITE MISSING -2", "MEDIA WRITE GROW -27",
                "MEDIA WRITE PROTECTED -13", "MEDIA WRITE 509 43",
                "MEDIA WRITE READBACK 509 " + patch.hex(), "MEDIA COMPLETE 120"]
        check_writer(rows, "write", patch, protected=True)
        with self.assertRaises(ValueError):
            check_writer(rows[:3] + rows[4:], "write", patch, protected=True)


if __name__ == "__main__":
    unittest.main()
