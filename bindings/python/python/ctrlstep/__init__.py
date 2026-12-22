"""Typed workflows and async access to the native CtrlStep client."""

import asyncio
import json
import math
from collections.abc import Awaitable, Callable
from typing import Any, Protocol, TypedDict

from ._native import Busy as Busy
from ._native import Cancelled as Cancelled
from ._native import Claim as Claim
from ._native import CtrlStepError as CtrlStepError
from ._native import Frontier as Frontier
from ._native import Lease as Lease
from ._native import Morsels as Morsels
from ._native import NativeClient


class _TaskOptions(TypedDict, total=False):
    needs: list[str]
    max_attempts: int
    retry_seconds: int


class Task(_TaskOptions):
    id: str
    activity: str


class _WorkflowOptions(TypedDict, total=False):
    input: Any
    delay_seconds: int


class Workflow(_WorkflowOptions):
    key: str
    name: str
    version: str
    tasks: list[Task]


class ActivityContext(Protocol):
    """Data available to a registered activity, independent of the executor."""

    @property
    def run_id(self) -> str: ...
    @property
    def task(self) -> str: ...
    @property
    def activity(self) -> str: ...
    @property
    def attempt(self) -> int: ...
    @property
    def input(self) -> Any: ...
    @property
    def parents(self) -> dict[str, Any]: ...


def _check_json(value: Any) -> None:
    # Match serde_json::Value. Avoid integer rounding and collisions caused
    # by json.dumps coercing dictionary keys to strings.
    if isinstance(value, int):
        if not -(2**63) <= value < 2**64:
            raise ValueError
    elif isinstance(value, float):
        if abs(value) >= 2**53:
            raise ValueError
    elif isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                raise TypeError
            _check_json(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            _check_json(child)


def _encode(value: Any) -> str:
    try:
        _check_json(value)
        return json.dumps(value, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError, RecursionError):
        pass
    raise CtrlStepError("expected JSON data")


class Client:
    """Use separate instances for the operator and worker credentials."""

    def __init__(self, base: str, token: str):
        self._client = NativeClient(base, token)

    async def submit(self, workflow: Workflow) -> str:
        return await self._client.submit(_encode(workflow))

    async def run(self, run_id: str) -> dict[str, Any]:
        return json.loads(await self._client.run(run_id))

    async def cancel(self, run_id: str) -> dict[str, Any]:
        return json.loads(await self._client.cancel(run_id))

    async def claim(self, activity: str) -> Lease | None:
        return await self._client.claim(activity)

    async def renew(self, lease: Lease) -> dict[str, Any]:
        return json.loads(await self._client.renew(lease))

    async def resolve(
        self, lease: Lease, *, output: Any = None, error: str | None = None
    ) -> dict[str, Any]:
        """Publish JSON success or an explicitly public failure message."""
        if error is not None and output is not None:
            raise ValueError("provide either output or error")
        return json.loads(await self._client.resolve(lease, _encode(output), error))

    async def run_one(
        self,
        activity: str,
        callback: Callable[[ActivityContext], Awaitable[Any]],
        *,
        heartbeat_seconds: float,
    ) -> bool:
        """Run one claim, returning False when idle. Renew until the callback ends."""
        if not math.isfinite(heartbeat_seconds) or heartbeat_seconds <= 0:
            raise ValueError("heartbeat_seconds must be finite and positive")
        lease = await self.claim(activity)
        if lease is None:
            return False

        async def invoke() -> tuple[bool, Any]:
            try:
                result = await callback(lease)
                # Detach nested objects before another coroutine can mutate them.
                return True, json.loads(_encode(result))
            except Exception:  # noqa: BLE001
                # Keep local exceptions, inputs and tracebacks out of the ledger.
                return False, None

        work = asyncio.create_task(invoke())
        try:
            while not work.done():
                done, _ = await asyncio.wait([work], timeout=heartbeat_seconds)
                if not done:
                    await self.renew(lease)
        finally:
            # Discard even a late result from a handler that swallowed cancellation.
            if not work.done():
                work.cancel()
                await asyncio.gather(work, return_exceptions=True)

        # Never turn a lost response to a publication into a second publication.
        success, result = work.result()
        if not success:
            await self.resolve(lease, error="activity failed")
            raise CtrlStepError("activity failed")
        await self.resolve(lease, output=result)
        return True


from .embedded import run_local as run_local
