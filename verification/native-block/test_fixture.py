"""Host controls for byte comparisons and false acceptance of partial guest readbacks."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from fixture import check, make


class FixtureTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.disk = self.root / "disk.img"
        self.receipt = self.root / "receipt.json"
        self.readbacks = self.root / "readbacks"
        self.readbacks.mkdir()
        # Construct arbitrary data independently of the fixture generator.
        self.blocks = [bytes((position + 37 * sector) % 256 for position in range(512))
                       for sector in range(7)]
        self.disk.write_bytes(b"".join(self.blocks))
        digest = hashlib.sha256(self.disk.read_bytes()).hexdigest()
        self.result = {"capacity_sectors": 7, "sector_bytes": 512, "sectors": [0, 3, 6],
                       "read_lengths": [512] * 3, "disk_sha256_before": digest, "disk_sha256_after": digest}
        for index in self.result["sectors"]:
            (self.readbacks / f"sector-{index}.bin").write_bytes(self.blocks[index])

    def verify(self, **changes):
        self.receipt.write_text(json.dumps(dict(self.result, **changes)))
        return check(self.disk, self.receipt, self.readbacks, None)

    def test_arbitrary_disk(self):
        result = self.verify()
        self.assertEqual(result["verified_sectors"], [0, 3, 6])
        self.assertEqual(result["verified_bytes"], 1536)

    def test_sampled_sectors_must_be_distinguishable(self):
        for original, alias in ((0, 3), (0, 6), (3, 6)):
            blocks = self.blocks.copy()
            blocks[alias] = blocks[original]
            data = b"".join(blocks)
            self.disk.write_bytes(data)
            for index in self.result["sectors"]:
                (self.readbacks / f"sector-{index}.bin").write_bytes(blocks[index])
            digest = hashlib.sha256(data).hexdigest()
            with self.subTest(original=original, alias=alias), self.assertRaisesRegex(ValueError, "distinct"):
                self.verify(disk_sha256_before=digest, disk_sha256_after=digest)

    def test_geometry_order_and_lengths(self):
        for changes in ({"capacity_sectors": 8}, {"sector_bytes": 1024},
                        {"sectors": [0, 3, 3]}, {"sectors": [0, 3]}, {"sectors": [0, 6, 3]},
                        {"sectors": [0.0, 3, 6]}, {"read_lengths": [512, 511, 512]},
                        {"read_lengths": [512, 512]}, {"read_lengths": [512, 512.0, 512]}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.verify(**changes)

    def test_all_bytes_and_sector_files(self):
        last = self.readbacks / "sector-6.bin"
        data = self.blocks[-1]
        for malformed in (data[:-1], data + b"x", data[:-1] + bytes([data[-1] ^ 1]), self.blocks[3]):
            last.write_bytes(malformed)
            with self.assertRaises(ValueError):
                self.verify()
        last.unlink()
        with self.assertRaises(ValueError):
            self.verify()
        last.write_bytes(data)
        (self.readbacks / "sector-06.bin").write_bytes(data)
        with self.assertRaises(ValueError):
            self.verify()

    def test_whole_disk_identity(self):
        for key in ("disk_sha256_before", "disk_sha256_after"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.verify(**{key: "0" * 64})
        with self.disk.open("r+b") as disk:
            disk.seek(512)
            disk.write(b"changed")
        with self.assertRaises(ValueError):
            self.verify()
        with self.disk.open("ab") as disk:
            disk.write(b"x")
        with self.assertRaises(ValueError):
            self.verify()

    def test_seeded_creation_and_verification(self):
        first, second, third = [self.root / name for name in ("a", "b", "c")]
        seed = bytes.fromhex("00ef83ab")
        identity = make(first, 7, seed)
        self.assertEqual(identity, make(second, 7, seed))
        self.assertNotEqual(identity, make(third, 7, b"other"))
        with self.assertRaises(FileExistsError):
            make(first, 7, seed)
        with self.assertRaises(ValueError):
            make(self.root / "small", 2, seed)
        data = first.read_bytes()
        self.assertEqual(len({data[offset:offset+512] for offset in range(0, len(data), 512)}), 7)
        for index in self.result["sectors"]:
            (self.readbacks / f"sector-{index}.bin").write_bytes(data[512*index:512*(index+1)])
        self.result.update(disk_sha256_before=identity["disk_sha256"], disk_sha256_after=identity["disk_sha256"])
        self.receipt.write_text(json.dumps(self.result))
        self.assertEqual(check(first, self.receipt, self.readbacks, seed)["verified_bytes"], 1536)
        with self.assertRaises(ValueError):
            check(first, self.receipt, self.readbacks, b"wrong")
        with first.open("r+b") as disk:
            disk.seek(512)
            disk.write(bytes([data[512] ^ 1]))
        updated = hashlib.sha256(first.read_bytes()).hexdigest()
        self.result.update(disk_sha256_before=updated, disk_sha256_after=updated)
        self.receipt.write_text(json.dumps(self.result))
        with self.assertRaises(ValueError):
            check(first, self.receipt, self.readbacks, seed)


if __name__ == "__main__":
    unittest.main()
