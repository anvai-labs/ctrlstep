"""One durable activity or two concurrent activities followed by a durable join."""

import asyncio
import os
import uuid
from contextlib import asynccontextmanager
from datetime import timedelta

from temporalio import activity, workflow
from temporalio.client import Client
from temporalio.common import RetryPolicy
from temporalio.worker import Worker


@activity.defn
async def add(pair: list[int]) -> int:
    if os.getenv("BENCH_LAKE_DSN"):
        from table_read import checksum

        return await checksum(pair[0])
    return pair[0] + pair[1]


@workflow.defn
class Measure:
    @workflow.run
    async def run(self, shape: str, n: int) -> int:
        def step(a, b):
            return workflow.execute_activity(
                add,
                [a, b],
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=RetryPolicy(maximum_attempts=1),
            )

        if shape == "single":
            return await step(n, 1)
        left, right = await asyncio.gather(step(n, 1), step(n, 2))
        return await step(left, right)


@asynccontextmanager
async def client():
    conn = await Client.connect(os.environ["BENCH_ADDRESS"], namespace="bench")

    async def execute(shape, n):
        return await conn.execute_workflow(
            Measure.run, args=[shape, n], id=uuid.uuid4().hex, task_queue="measure"
        )

    yield execute


async def work():
    conn = await Client.connect(os.environ["BENCH_ADDRESS"], namespace="bench")
    await Worker(
        conn,
        task_queue="measure",
        workflows=[Measure],
        activities=[add],
        max_concurrent_activities=8,
    ).run()
