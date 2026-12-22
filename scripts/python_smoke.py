"""Exercise the installed Python wheel with the real service and receipt worker."""

import asyncio
import os
import secrets
from contextlib import contextmanager

from ctrlstep import Client, CtrlStepError, Lease, Workflow
from smoke import ROOT, database, port, service


@contextmanager
def rejected(message):
    try:
        yield
    except CtrlStepError as exc:
        assert message in str(exc), exc
        assert exc.__context__ is None
    else:
        raise AssertionError(f"expected {message}")


def graph(key: str) -> Workflow:
    return {
        "key": key,
        "name": "shipment",
        "version": "v1",
        "tasks": [
            {"id": "read", "activity": "review", "max_attempts": 1},
            {"id": "check", "activity": "verify", "needs": ["read"]},
            {"id": "report", "activity": "receipt", "needs": ["check"]},
        ],
        "input": {"batch": "α"},
    }


async def exercise(base, operator, worker):
    api, host = Client(base, operator), Client(base, worker)
    assert operator not in repr(api) and worker not in repr(host)
    with rejected("401"):
        await api.claim("review")
    with rejected("401"):
        await host.submit(graph("mixed"))
    with rejected("invalid workflow"):
        await api.submit(dict(graph("invalid"), code="forbidden"))
    first, duplicate = await asyncio.gather(
        *(api.submit(graph("mixed")) for _ in range(2))
    )
    assert first == duplicate
    with rejected("409"):
        await api.submit(dict(graph("mixed"), version="v2"))
    assert await host.claim("verify") is None
    lease = await host.claim("review")
    assert isinstance(lease, Lease) and not hasattr(lease, "token")
    assert (lease.run_id, lease.task, lease.activity) == (first, "read", "review")
    assert lease.attempt == 1 and lease.input == {"batch": "α"} and lease.parents == {}
    assert await host.renew(lease) == {}
    assert await host.resolve(lease, output={"n": 7}) == {}
    with rejected("409"):
        await host.resolve(lease, output=None)

    calls = []

    async def verify(task):
        calls.append(task.task)
        assert task.parents == {"read": {"n": 7}}
        # Outlive the fixture's two second lease.
        await asyncio.sleep(2.2)
        return task.parents["read"]["n"]

    assert await host.run_one("verify", verify, heartbeat_seconds=0.2)
    assert not await host.run_one("verify", verify, heartbeat_seconds=0.2)
    assert calls == ["check"]
    receipt = ROOT / "target" / os.getenv("PROFILE", "debug") / "examples/worker"
    process = await asyncio.create_subprocess_exec(
        receipt,
        "--once",
        env=dict(
            os.environ,
            CTRLSTEP_URL=base,
            CTRLSTEP_WORKER_TOKEN=worker,
            CTRLSTEP_ACTIVITY="receipt",
        ),
    )
    assert await asyncio.wait_for(process.wait(), 10) == 0
    detail = await api.run(first)
    assert detail["state"] == "succeeded"
    report = next(t for t in detail["tasks"] if t["id"] == "report")
    assert report["output"] == {"input": {"batch": "α"}, "parents": {"check": 7}}

    async def fail(task):
        calls.append(task.task)
        raise RuntimeError("sensitive input")

    failed = await api.submit(graph("failure"))
    with rejected("activity failed"):
        await host.run_one("review", fail, heartbeat_seconds=0.2)
    detail = await api.run(failed)
    assert detail["state"] == "failed" and "sensitive input" not in str(detail)
    assert await host.claim("verify") is None
    assert calls == ["check", "read"]

    cancelled = await api.submit(graph("cancel"))
    stopped = asyncio.Event()

    async def lose_lease(task):
        assert task.run_id == cancelled
        assert await api.cancel(cancelled) == {"state": "cancelled"}
        try:
            await asyncio.Future()
        finally:
            stopped.set()

    with rejected("409"):
        await asyncio.wait_for(
            host.run_one("review", lose_lease, heartbeat_seconds=0.1), 5
        )
    assert stopped.is_set() and (await api.run(cancelled))["state"] == "cancelled"
    return first


async def reopen(base, operator, run_id):
    api = Client(base, operator)
    assert await api.submit(graph("mixed")) == run_id
    assert (await api.run(run_id))["state"] == "succeeded"


if __name__ == "__main__":
    operator, worker = secrets.token_hex(24), secrets.token_hex(24)
    listen = f"127.0.0.1:{port()}"
    with database() as dsn:
        with service(dsn, listen, operator, worker) as base:
            run_id = asyncio.run(exercise(base, operator, worker))
        with service(dsn, listen, operator, worker) as base:
            asyncio.run(reopen(base, operator, run_id))
    print(
        "Python and Rust activities, idempotency, renewal, failure, cancellation and restart passed"
    )
