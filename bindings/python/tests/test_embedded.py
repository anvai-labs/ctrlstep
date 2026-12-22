"""Run against the installed wheel with no PostgreSQL, HTTP or provider setup."""

import asyncio
import json
import unittest

from ctrlstep import CtrlStepError, run_local
from ctrlstep._native import LocalRun


def workflow():
    def task(name, *needs):
        return {
            "id": name,
            "activity": "check",
            "needs": list(needs),
            "max_attempts": 1,
        }

    return {
        "name": "review",
        "version": "v1",
        "key": "commit-1",
        "input": {"files": ["a.py"]},
        "tasks": [
            task("report", "lint", "tests"),
            task("lint"),
            task("tests"),
            task("slow"),
        ],
    }


class Embedded(unittest.IsolatedAsyncioTestCase):
    async def test_ready_joins_skip_an_unrelated_slow_root(self):
        gate = asyncio.Event()
        started = asyncio.Event()
        visits = []
        active = peak = 0

        async def check(ctx):
            nonlocal active, peak
            active += 1
            peak = max(active, peak)
            visits.append(ctx.task)
            try:
                self.assertEqual(ctx.input["files"].pop(), "a.py")
                if ctx.task == "slow":
                    started.set()
                    await gate.wait()
                if ctx.task == "tests":
                    await started.wait()
                if ctx.task == "report":
                    self.assertEqual(
                        ctx.parents, {"tests": ["tests"], "lint": ["lint"]}
                    )
                    ctx.parents["tests"].clear()
                    gate.set()
                return [ctx.task]
            finally:
                active -= 1

        result = await asyncio.wait_for(
            run_local(workflow(), {"check": check}, max_parallel=2), 3
        )
        self.assertEqual(peak, 2)
        self.assertEqual(set(visits), {"lint", "tests", "slow", "report"})
        self.assertEqual(len(visits), 4)
        self.assertEqual(result["tests"], ["tests"])
        self.assertEqual(list(result), ["report", "lint", "tests", "slow"])

    async def test_invalid_input_never_starts_user_code(self):
        calls = []

        async def check(ctx):
            calls.append(ctx.task)

        for patch in [
            {"needs": ["report"]},
            {"max_attempts": 2},
            {"retry_seconds": 3},
            {"needs": ["missing"]},
            {"activity": "absent"},
        ]:
            w = workflow()
            w["tasks"][3].update(patch)
            if patch == {"needs": ["report"]}:
                w["tasks"][0]["needs"].append("slow")
            with self.assertRaises(CtrlStepError):
                await run_local(w, {"check": check})
        with self.assertRaises(CtrlStepError):
            await run_local(dict(workflow(), delay_seconds=1), {"check": check})
        with self.assertRaises(ValueError):
            await run_local(workflow(), {"check": check}, max_parallel=0)
        self.assertEqual(calls, [])

    async def test_lossy_json_never_reaches_handlers_or_join(self):
        calls = []

        async def check(ctx):
            calls.append(ctx.task)
            return {"missing": [2**64]}

        for bad in [
            1.2345678901234568e18,
            -float(2**53),
            2**64,
            2**64 + 1,
            -(2**63) - 1,
            {1: 2, "1": 3},
        ]:
            w = dict(workflow(), input={"id": [bad]})
            with self.assertRaisesRegex(CtrlStepError, "JSON"):
                await run_local(w, {"check": check})
        self.assertEqual(calls, [])
        with self.assertRaisesRegex(CtrlStepError, "JSON"):
            await run_local(workflow(), {"check": check})
        self.assertEqual(calls, ["lint"])

    async def test_failure_drains_started_siblings_and_never_releases_report(self):
        entered, cleanup = asyncio.Event(), asyncio.Event()
        visits = []

        async def check(ctx):
            visits.append(ctx.task)
            if ctx.task == "lint":
                await entered.wait()
                raise RuntimeError("lint failed")
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                cleanup.set()

        with self.assertRaisesRegex(RuntimeError, "lint failed"):
            await asyncio.wait_for(
                run_local(workflow(), {"check": check}, max_parallel=2), 3
            )
        self.assertTrue(cleanup.is_set())
        self.assertEqual(visits, ["lint", "tests"])

    async def test_caller_cancellation_drains_work(self):
        started, cleanup = asyncio.Event(), asyncio.Event()

        async def check(ctx):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cleanup.set()

        task = asyncio.create_task(run_local(workflow(), {"check": check}))
        await asyncio.wait_for(started.wait(), 3)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(cleanup.is_set())

    def test_invalid_completion_batch_is_atomic(self):
        run = LocalRun(json.dumps(workflow()), 2)
        self.assertEqual(run.advance([]), [1, 2])
        for invalid in [[1, 1], [1, 0], [1, 4], [1, 3]]:
            with self.assertRaises(CtrlStepError):
                run.advance(invalid)
        self.assertEqual(run.advance([2, 1]), [3, 0])
        self.assertEqual(run.advance([0, 3]), [])
        with self.assertRaises(CtrlStepError):
            run.advance([0])
