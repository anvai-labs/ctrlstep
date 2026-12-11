"""Two pre-registered Hatchet DAGs, with ordinary non-durable activity workers."""

import os
from contextlib import asynccontextmanager

from hatchet_sdk import Context, Hatchet
from pydantic import BaseModel


class Input(BaseModel):
    n: int


class Output(BaseModel):
    value: int


hatchet = Hatchet()
single = hatchet.workflow(name="Single", input_validator=Input)
join = hatchet.workflow(name="Join", input_validator=Input)


@single.task(name="result", retries=0)
async def single_result(input: Input, ctx: Context) -> Output:
    if os.getenv("BENCH_LAKE_DSN"):
        from table_read import checksum

        return Output(value=await checksum(input.n))
    return Output(value=input.n + 1)


@join.task(retries=0)
async def left(input: Input, ctx: Context) -> Output:
    return Output(value=input.n + 1)


@join.task(retries=0)
async def right(input: Input, ctx: Context) -> Output:
    return Output(value=input.n + 2)


@join.task(name="result", parents=[left, right], retries=0)
async def join_result(input: Input, ctx: Context) -> Output:
    return Output(value=ctx.task_output(left).value + ctx.task_output(right).value)


@asynccontextmanager
async def client():
    async def execute(shape, n):
        graph = single if shape == "single" else join
        result = await graph.aio_run(Input(n=n))
        return result["result"]["value"]

    yield execute
