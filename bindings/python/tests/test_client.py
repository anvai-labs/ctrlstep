"""Exercise the worker's publication boundaries independently of server fencing."""

import asyncio
import unittest

from ctrlstep import Client, CtrlStepError


class Worker(Client):
    def __init__(self):
        self.claims = 0
        self.resolutions = []
        self.started = asyncio.Event()
        self.stopped = asyncio.Event()

    async def claim(self, activity):
        self.claims += 1
        return object()

    async def renew(self, lease):
        raise CtrlStepError("lost lease")

    async def resolve(self, lease, *, output=None, error=None):
        self.resolutions.append((output, error))
        raise CtrlStepError("response lost")

    async def work(self, lease):
        self.started.set()
        try:
            await asyncio.Future()
        except asyncio.CancelledError:
            return "late output"
        finally:
            self.stopped.set()


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_lost_renewal_discards_late_output(self):
        worker = Worker()
        with self.assertRaisesRegex(CtrlStepError, "lost lease"):
            await worker.run_one("review", worker.work, heartbeat_seconds=0.01)
        self.assertTrue(worker.stopped.is_set())
        self.assertEqual(worker.resolutions, [])

    async def test_caller_cancellation_drains_callback(self):
        worker = Worker()
        task = asyncio.create_task(
            worker.run_one("review", worker.work, heartbeat_seconds=10)
        )
        await asyncio.wait_for(worker.started.wait(), 5)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(worker.stopped.is_set())
        self.assertEqual(worker.resolutions, [])

    async def test_no_replay_after_ambiguous_publication(self):
        worker = Worker()
        calls = []

        async def complete(lease):
            calls.append(lease)
            return 42

        with self.assertRaisesRegex(CtrlStepError, "response lost"):
            await worker.run_one("review", complete, heartbeat_seconds=1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(worker.resolutions, [(42, None)])

    async def test_callback_result_is_snapshotted_before_yield(self):
        worker = Worker()

        async def complete(lease):
            batch = [1, 2, 3]
            asyncio.get_running_loop().call_soon(batch.clear)
            return {"batch": batch}

        with self.assertRaisesRegex(CtrlStepError, "response lost"):
            await worker.run_one("review", complete, heartbeat_seconds=1)
        self.assertEqual(worker.resolutions, [({"batch": [1, 2, 3]}, None)])

    async def test_invalid_heartbeat_before_claim(self):
        worker = Worker()
        for value in (0, -1, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                await worker.run_one("review", worker.work, heartbeat_seconds=value)
        self.assertEqual(worker.claims, 0)

    async def test_transport_error_omits_url_and_token(self):
        api = Client("invalid://private", "secret")
        with self.assertRaises(CtrlStepError) as failure:
            await asyncio.wait_for(api.claim("review"), 5)
        self.assertEqual(str(failure.exception), "CtrlStep transport error")
