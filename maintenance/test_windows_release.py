"""Version checks cover the stable transition without publishing a stable build."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "portable/windows"))
from release_version import windows_file_version


class WindowsRelease(unittest.TestCase):
    def test_order_across_final_and_patch(self):
        versions = ["2.0.0-rc.1", "2.0.0-rc.9", "2.0.0-rc.10", "2.0.0-rc.65533",
                    "2.0.0", "2.0.1-rc.1", "2.0.1", "2.1.0-rc.1", "3.0.0-rc.1"]
        native = [tuple(map(int, windows_file_version(v).split("."))) for v in versions]
        self.assertEqual(native, sorted(set(native)))
        self.assertEqual(native[1], (2, 0, 0, 9))
        self.assertEqual(native[4], (2, 0, 0, 65534))

    def test_no_ambiguous_or_out_of_range_versions(self):
        for version in ["v2.0.0", "2.0.0.1", "02.0.0", "2.0", "2.0.0-rc.0",
                        "2.0.0-rc.01", "2.0.0-rc.65534", "2.0.0-rc.65535",
                        "2.0.0-rc.10+test", "2.0.0\n", "2.0.0-rc.９", "65535.1.0", "0.65536.0"]:
            with self.subTest(version=version), self.assertRaises(ValueError):
                windows_file_version(version)
