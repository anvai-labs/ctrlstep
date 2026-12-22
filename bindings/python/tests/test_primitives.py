"""Consumer checks against the installed native extension."""

import unittest

from ctrlstep import Busy, Cancelled, CtrlStepError, Frontier, Morsels


class Primitives(unittest.TestCase):
    def test_barrier(self):
        run = Frontier([("join", ["a", "b"]), ("a", []), ("b", [])])
        self.assertEqual(run.ready(), [1, 2])
        with self.assertRaises(CtrlStepError):
            run.succeed(0)
        self.assertEqual(run.succeed(2), [])
        self.assertEqual(run.succeed(1), [0])
        with self.assertRaises(CtrlStepError):
            run.succeed(1)
        self.assertEqual(run.succeed(0), [])
        self.assertEqual(run.ready(), [])
        with self.assertRaises(CtrlStepError):
            Frontier([("bad", ["bad"])])

    def test_busy_is_distinct_from_drained(self):
        work = Morsels(3, grain=2, width=1)
        first = work.try_claim()
        self.assertEqual((first.start, first.stop), (0, 2))
        with self.assertRaises(Busy):
            work.try_claim()
        first.finish()
        with self.assertRaises(CtrlStepError):
            first.finish()
        last = work.try_claim()
        self.assertEqual((last.start, last.stop), (2, 3))
        last.finish()
        self.assertIsNone(work.try_claim())

    def test_abandon_cancels_and_rejects_late_acceptance(self):
        for close in ("abandon", "cancel"):
            work = Morsels(9, grain=1, width=2)
            first, second = work.try_claim(), work.try_claim()
            if close == "abandon":
                first.abandon()
            else:
                work.cancel()
            with self.assertRaises(Cancelled):
                second.finish()
            with self.assertRaises(Cancelled):
                work.try_claim()
        with self.assertRaises(ValueError):
            Morsels(1, grain=0, width=1)
