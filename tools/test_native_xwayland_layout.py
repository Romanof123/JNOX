import tempfile
import unittest
from pathlib import Path

import scheduling_footprint as elf
from native_amc_roots import expected_roots
from native_xwayland_layout import IMAGE, PAGE, SPACE_BYTES, image_ranges


class LayoutTests(unittest.TestCase):
    def test_six_linked_spaces_and_bounds(self):
        base = 0x40800000
        def roots(address, size, selected):
            return expected_roots([("native_el0_mmu6SPACES", address, size)], 6,
                                  xwayland_standby=selected)
        self.assertEqual(roots(base, 6 * SPACE_BYTES, True),
                         [((i + 1) << 48) | (base + i * SPACE_BYTES) for i in range(6)])
        for address, size, selected in [(base, 6 * SPACE_BYTES, False), (base + 1, 6 * SPACE_BYTES, True),
                                        (0x47fff000, 6 * SPACE_BYTES, True), (base, 6 * SPACE_BYTES - 1, True)]:
            with self.subTest(address=address, size=size, selected=selected), self.assertRaises(ValueError):
                roots(address, size, selected)

    def test_each_process_checks_last_writable_load_extent(self):
        data = bytearray(4 * PAGE)
        elf.HEADER.pack_into(data, 0, b"\x7fELF\x02\x01\x01", 2, 183, 1, IMAGE[0], 64, 0, 0, 64, 56, 3, 0, 0, 0)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "probe.elf"
            for extra in (0, 1):
                for i, flags in enumerate((5, 4, 6)):
                    va = IMAGE[0] + i * PAGE
                    mem = PAGE if i < 2 else IMAGE[1] - va + extra
                    elf.PROGRAM.pack_into(data, 64 + i * 56, 1, flags, (i + 1) * PAGE, va, va, 4, mem, PAGE)
                path.write_bytes(data)
                if extra:
                    with self.assertRaises(ValueError):
                        image_ranges(path)
                else:
                    self.assertEqual([r["flags"] for r in image_ranges(path)], [5, 4, 6])


if __name__ == "__main__":
    unittest.main()
