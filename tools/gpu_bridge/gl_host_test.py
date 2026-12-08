"""Run hardware GL request, renderer and pixel checks on a Windows host."""
import unittest

from gl_host import DESKTOP, EMBEDDED, Unsupported, draw


class HardwareDrawTest(unittest.TestCase):
    def test_version_profile_matrix(self):
        # Non-primary colors catch RGB channel swaps and constant frame replay.
        for api, versions in (('gl', DESKTOP), ('gles', EMBEDDED)):
            for major, minor in sorted(versions):
                profiles = ('core', 'compat') if api == 'gl' and (major, minor) >= (3, 2) else ('default',)
                for profile in profiles:
                    with self.subTest(api=api, version=(major, minor), profile=profile):
                        left = (31 + major, 63 + minor, 215)
                        right = (157, 79 + len(profile), 11)
                        version, renderer, pixels = draw(api, major, minor, profile, left, right)
                        row = bytes((*left, 255)) * 4 + bytes((*right, 255)) * 4
                        self.assertEqual(pixels, row * 8)
                        self.assertTrue(version and renderer)

    def test_invalid_request_fails_closed(self):
        for api, major, minor, profile in (
                ('gl', 4, 7, 'core'), ('gl', 2, 0, 'core'),
                ('gles', 2, 1, 'default'), ('gles', 3, 2, 'compat')):
            with self.subTest(api=api, major=major, minor=minor, profile=profile):
                with self.assertRaises(Unsupported):
                    draw(api, major, minor, profile, (0, 0, 0), (1, 1, 1))
        with self.assertRaises(ValueError):
            draw('gl', 4, 6, 'core', (256, 0, 0), (0, 255, 0))


if __name__ == '__main__':
    unittest.main()
