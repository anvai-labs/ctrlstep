import unittest

from compare import summarize


class Gate(unittest.TestCase):
    def test_single_outlier_and_measured_slowdown(self):
        samples = [(100, 200)] * 8 + [(100, 10000)]
        self.assertEqual(summarize(samples, 3)["ratio"], 2)
        self.assertTrue(summarize(samples, 3)["passed"])
        self.assertFalse(summarize([(100, 301)] * 9, 3)["passed"])

    def test_require_paired_positive_samples(self):
        for samples in [[], [(1, 1)] * 8, [(0, 1)] * 9, [(2, -1)] * 9]:
            with self.assertRaises(ValueError):
                summarize(samples, 3)
