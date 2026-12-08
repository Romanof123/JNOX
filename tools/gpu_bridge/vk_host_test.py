"""Hardware smoke test. Run with python -B tools/gpu_bridge/vk_host_test.py."""

import unittest

from vk_host import Unsupported, draw


class VulkanHostTest(unittest.TestCase):
    def test_requests_draw_the_selected_colors(self):
        for minor in range(5):
            with self.subTest(api=f"1.{minor}"):
                left = (255 - 19 * minor, 7 * minor, 11 * minor)
                right = (5 * minor, 255 - 17 * minor, 23 * minor)
                version, renderer, pixels = draw("vk", 1, minor, "default", left, right)
                self.assertGreaterEqual(tuple(map(int, version.split(".")[:2])), (1, minor))
                self.assertIn("PCI ", renderer)
                expected_row = bytes((*left, 255)) * 4 + bytes((*right, 255)) * 4
                self.assertEqual(pixels, expected_row * 8)

    def test_invalid_version_profile_and_color(self):
        for args in (("vk", 1, 5, "default"), ("vk", 1, 0, "core"), ("gl", 1, 0, "default")):
            with self.subTest(args=args), self.assertRaises(Unsupported):
                draw(*args, (255, 0, 0), (0, 255, 0))
        with self.assertRaises(ValueError):
            draw("vk", 1, 0, "default", (0, 256, 0), (0, 0, 0))


if __name__ == "__main__":
    unittest.main()
