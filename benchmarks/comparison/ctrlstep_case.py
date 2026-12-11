"""Use the public HTTP API for dispatch, worker leases and terminal result reads."""

import asyncio
import os
import uuid
from contextlib import asynccontextmanager

import aiohttp


@asynccontextmanager
async def client():
    async with aiohttp.ClientSession(
        os.environ["BENCH_URL"],
        headers={"Authorization": "Bearer " + os.environ["BENCH_OPERATOR"]},
        raise_for_status=True,
    ) as session:

        async def execute(shape, n):
            names = ["result"] if shape == "single" else ["left", "right", "result"]
            tasks = [
                {"id": name, "activity": "measure", "max_attempts": 1} for name in names
            ]
            if shape == "join":
                tasks[-1]["needs"] = names[:2]
            async with session.post(
                "/v1/runs",
                json={
                    "name": shape,
                    "version": "v1",
                    "key": uuid.uuid4().hex,
                    "tasks": tasks,
                    "input": {"n": n},
                },
            ) as response:
                rid = (await response.json())["id"]
            while True:
                async with session.get("/v1/runs/" + rid) as response:
                    run = await response.json()
                if run["state"] == "succeeded":
                    return next(
                        t["output"] for t in run["tasks"] if t["id"] == "result"
                    )
                if run["state"] != "running":
                    raise RuntimeError(run["state"])
                await asyncio.sleep(0.005)

        yield execute


async def work():
    async with aiohttp.ClientSession(
        os.environ["BENCH_URL"],
        headers={"Authorization": "Bearer " + os.environ["BENCH_WORKER"]},
        raise_for_status=True,
    ) as session:

        async def slot():
            while True:
                async with session.post(
                    "/v1/claim", json={"activity": "measure"}
                ) as response:
                    lease = await response.json()
                if lease is None:
                    await asyncio.sleep(0.005)
                    continue
                parents = lease["parents"]
                value = (
                    (parents["left"] + parents["right"])
                    if parents
                    else lease["input"]["n"] + (2 if lease["task"] == "right" else 1)
                )
                if os.getenv("BENCH_LAKE_DSN"):
                    from table_read import checksum

                    value = await checksum(lease["input"]["n"])
                identity = {k: lease[k] for k in ("task", "run_id", "token")}
                async with session.post(
                    "/v1/resolve",
                    json={
                        **identity,
                        "outcome": {"status": "success", "output": value},
                    },
                ) as response:
                    await response.read()

        await asyncio.gather(*(slot() for _ in range(8)))
