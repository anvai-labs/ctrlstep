"""The installed metadata and ABI must have the same supported floor."""

import sys
import unittest
from importlib.metadata import distribution


class Packaging(unittest.TestCase):
    def test_python_support(self):
        package = distribution("ctrlstep")
        self.assertGreaterEqual(sys.version_info[:2], (3, 12))
        self.assertEqual(package.metadata["Requires-Python"], ">=3.12")
        self.assertIn("Tag: cp312-abi3-", package.read_text("WHEEL"))
