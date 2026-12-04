"""AGY epoch placeholder reset-time regression."""

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
from quota import agy


class AgyEpochResetTests(unittest.TestCase):
    def test_placeholder_and_boundary_reset_times(self):
        self.assertIsNone(agy._reset("1970-01-01T00:00:00Z"))
        self.assertIsNone(agy._reset("1970-01-02T00:00:00Z"))
        self.assertEqual(agy._reset("1970-01-02T00:00:01Z"), "1970-01-02T00:00:01Z")
        self.assertEqual(agy._reset("2026-12-10T06:30:34Z"), "2026-12-10T06:30:34Z")


if __name__ == "__main__":
    unittest.main()
