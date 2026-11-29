"""Host controls for the disposable disk, independent postimage, and native completion gate."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from write_runner import boot, check_rows, compare_disk, prepare_expected, snapshot, writable_device, writer_rows


class WriteRunnerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.before = self.root / "before"
        self.after = self.root / "after"
        self.raw = b"".join(bytes([i]) * 512 for i in range(7))
        self.before.write_bytes(self.raw)
        self.middle, self.last = self.root / "middle", self.root / "last"
        self.middle.write_bytes(bytes(range(256)) * 2)
        self.last.write_bytes(bytes(reversed(range(256))) * 2)

    def test_source_preserved_separate_copy_and_full_postimage(self):
        disk = self.root / "trial"
        snapshot(self.before, disk)
        with self.assertRaises(FileExistsError):
            snapshot(self.before, disk)
        self.assertFalse(os.path.samefile(disk, self.before))
        self.assertEqual(prepare_expected(self.before, self.after, [self.middle, self.last]), 7)
        wanted = self.raw[:3*512] + self.middle.read_bytes() + self.raw[4*512:6*512] + self.last.read_bytes()
        self.assertEqual(self.after.read_bytes(), wanted)
        self.assertEqual(self.before.read_bytes(), self.raw)
        with self.assertRaises(ValueError):
            compare_disk(disk, self.after)
        disk.write_bytes(wanted)
        compare_disk(disk, self.after)
        for offset in (0, 512, 3*512, 4*512-1, 4*512, 5*512, 7*512-1):
            corrupted = bytearray(wanted)
            corrupted[offset] ^= 1
            disk.write_bytes(corrupted)
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                compare_disk(disk, self.after)
        for wrong_size in (wanted[:-1], wanted + b"x"):
            disk.write_bytes(wrong_size)
            with self.assertRaises(ValueError):
                compare_disk(disk, self.after)

    def test_payload_size_changes_and_distinctness(self):
        for n, payload in enumerate((b"x"*511, b"x"*513, bytes([3])*512, bytes(512), self.last.read_bytes())):
            self.middle.write_bytes(payload)
            with self.subTest(case=n), self.assertRaises(ValueError):
                prepare_expected(self.before, self.root / f"attempt{n}", [self.middle, self.last])

    def test_only_regular_disk_inputs(self):
        with self.assertRaises(ValueError):
            snapshot(self.root, self.root / "copy")
        if hasattr(os, "mkfifo"):
            fifo = self.root / "pipe"
            os.mkfifo(fifo)
            with self.assertRaises(ValueError):
                snapshot(fifo, self.root / "copy-fifo")

    def test_block_nodes_and_flush_controls(self):
        for readonly, flush in ((False, True), (False, False), (True, True)):
            args = writable_device(self.before, readonly=readonly, flush=flush)
            nodes = [json.loads(args[i+1]) for i, item in enumerate(args) if item == "-blockdev"]
            self.assertEqual([node["driver"] for node in nodes], ["file", "raw"])
            self.assertTrue(all(node["read-only"] == readonly for node in nodes))
            self.assertEqual(nodes[0]["filename"], str(self.before))
            self.assertIn("config-wce=off,werror=report,write-cache=" + ("on" if flush else "off"), args[-1])

    def test_missing_malformed_duplicate_and_premature_flush(self):
        rows = writer_rows(7)
        def encoded(lines):
            return ("\r\n".join(lines) + "\r\n").encode()
        self.assertEqual(check_rows(encoded(rows), rows), rows)
        for bad in (rows[:-1], rows[:-2] + rows[-2:][::-1], rows + [rows[-1]],
                    rows[:-1] + [rows[-1].replace("3 3", "3 2")],
                    rows[:-1] + [rows[-1][:-1] + "1"],
                    [row.replace("WRITE 6 512", "WRITE 3 512") for row in rows],
                    [row.replace("WRITE 3 512", "WRITE 3 511") for row in rows]):
            with self.subTest(rows=bad), self.assertRaises(ValueError):
                check_rows(encoded(bad), rows)

    def test_writer_validated_before_process_stop(self):
        rows = writer_rows(7)
        for name, emitted, valid in (("good", rows, True), ("missing-flush", rows[:-1], False)):
            directory = self.root / name
            proc = Mock()
            proc.poll.return_value = None
            def start(*args, **kwargs):
                data = emitted + ["NATIVE EL0 EXIT PID 0 113", "NATIVE EL0 EXIT PID 1 112"]
                (directory / "uart.bin").write_bytes(("\n".join(data) + "\n").encode())
                return proc
            def verify(raw):
                proc.terminate.assert_not_called()
                check_rows(raw, rows)
            with patch("tmpfs_boot.subprocess.Popen", side_effect=start):
                if valid:
                    self.assertEqual(boot("qemu", "kernel", directory, {0:113, 1:112}, False,
                                          validate_complete=verify), {0:113, 1:112})
                else:
                    with self.assertRaises(ValueError):
                        boot("qemu", "kernel", directory, {0:113, 1:112}, False, validate_complete=verify)
            proc.terminate.assert_called_once()


if __name__ == "__main__":
    unittest.main()
