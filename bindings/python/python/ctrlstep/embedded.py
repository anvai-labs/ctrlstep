"""Execute a bounded, single-attempt workflow without a service."""

import asyncio
import json
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from . import ActivityContext, CtrlStepError, Workflow, _encode
from ._native import LocalRun


@dataclass(frozen=True)
class _LocalActivity:
    run_id: str
    task: str
    activity: str
    input: Any
    parents: dict[str, Any]
    attempt: int = 1


async def run_local(
    workflow: Workflow,
    activities: Mapping[str, Callable[[ActivityContext], Awaitable[Any]]],
    *,
    max_parallel: int = 1,
) -> dict[str, Any]:
    """Run once and return outputs by task ID. No replay, leases or persistence."""
    if type(max_parallel) is not int or max_parallel <= 0:
        raise ValueError("max_parallel must be a positive integer")
    document = _encode(workflow)
    plan = LocalRun(document, min(max_parallel, 64))
    spec = json.loads(document)
    tasks = spec["tasks"]
    registry = dict(activities)
    if any(not callable(registry.get(t["activity"])) for t in tasks):
        raise CtrlStepError("unregistered activity")
    run_id = str(uuid4())
    encoded_input = _encode(spec.get("input"))
    outputs: dict[str, str] = {}

    async def execute(i: int) -> str:
        task = tasks[i]
        ctx = _LocalActivity(
            run_id,
            task["id"],
            task["activity"],
            json.loads(encoded_input),
            {name: json.loads(outputs[name]) for name in task.get("needs", [])},
        )
        return _encode(await registry[ctx.activity](ctx))

    pending: dict[asyncio.Task[str], int] = {}
    accepted: list[int] = []
    try:
        while True:
            for i in plan.advance(accepted):
                pending[asyncio.create_task(execute(i))] = i
            if not pending:
                return {t["id"]: json.loads(outputs[t["id"]]) for t in tasks}
            done, _ = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            accepted = []
            for future in done:
                i = pending.pop(future)
                outputs[tasks[i]["id"]] = future.result()
                accepted.append(i)
    finally:
        for future in pending:
            future.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
