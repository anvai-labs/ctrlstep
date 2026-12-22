# CtrlStep for Python

Install once with `python -m pip install ctrlstep==0.0.3`. Each CPython
3.10+ wheel includes both the graph primitives and the workflow SDK.
The supported targets are Linux x86-64 (glibc 2.28+), Apple Silicon macOS
and Windows x86-64.

## Choose the execution boundary

* Use `Frontier` for dependency readiness and `Morsels` for bounded slices
  when the host already owns execution, retries and state.
* Use `run_local` to run a workflow in the current event loop. Both local
  options run without a database or service.
* Use `Client` to submit, inspect, cancel and work on durable runs. The
  service owns leases, persistence and retries.

```python
from ctrlstep import Frontier, Morsels

graph = Frontier([("read", []), ("sum", ["read"])])
assert graph.ready() == [0]
work = Morsels(5, grain=2, width=1)
total = 0
while (claim := work.try_claim()) is not None:
    total += sum(range(claim.start, claim.stop))
    claim.finish()
assert graph.succeed(0) == [1]
assert total == 10
graph.succeed(1)
```

Indices follow declaration order. Mark a task successful only after the
host has accepted its result. Multiple claimants can share a work queue.
`Busy` means wait for outstanding work. `None` means drained. Abandoning
a claim cancels the queue and late completions raise `Cancelled`.
The caller supplies workers and handles backpressure.

```python
import asyncio
from ctrlstep import run_local

async def compute(ctx):
    return sum(ctx.parents.values()) if ctx.parents else ctx.input

spec = {
    "key": "example-1", "name": "sum", "version": "v1", "input": 5,
    "tasks": [
        {"id": "a", "activity": "compute", "max_attempts": 1},
        {"id": "b", "activity": "compute", "max_attempts": 1},
        {"id": "c", "activity": "compute", "needs": ["a", "b"], "max_attempts": 1},
    ],
}
result = asyncio.run(run_local(spec, {"compute": compute}, max_parallel=2))
assert result["c"] == 10
```

Local workflows use up to 64 tasks. Each must specify `max_attempts=1`
and zero or omitted retry and start delays. A task can run as soon as all
its parents succeed and a slot is available. The default is one slot.
Async handlers must yield and cooperate with cancellation. Concurrency
here does not create CPU threads. Each invocation is a fresh run, even
with the same key. Use JSON inputs and outputs.

Use string object keys, finite floats of magnitude below `2**53` and integers in the inclusive range
`[-2**63, 2**64 - 1]`. Encode larger identifiers as strings. Local and
remote activities snapshot outputs when their callbacks return. Use the
service built from this release (Rust 0.0.3) for round-trip float parsing.
Earlier servers may round a float before comparing idempotency keys.

## Build from source

Build this optional package from a checkout with Rust and CPython 3.10 or
later. The wheel includes the native extension. The Python package has no
runtime dependency on an HTTP library. A standalone Cargo workspace keeps
PyO3 out of the Rust library's dependency tree.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install 'maturin>=1.12,<2'
cd bindings/python
maturin develop --locked
```

## Submit a durable workflow

The operator owns the workflow key. Reuse a key for the same request when
recovering from a lost response. A different request under that key gets
HTTP 409. Keep executable code, local paths, secrets and private data out
of the graph, inputs, outputs and error messages. Send a reference for
anything a worker should fetch under its own authorization.

```python
from ctrlstep import Client, Workflow

async def submit(base: str, operator_token: str) -> str:
    client = Client(base, operator_token)
    workflow: Workflow = {
        "key": "shipment-73",
        "name": "shipment",
        "version": "v1",
        "input": {"batch": 73},
        "tasks": [
            {"id": "check", "activity": "review", "max_attempts": 1},
            {"id": "report", "activity": "receipt", "needs": ["check"]},
        ],
    }
    return await client.submit(workflow)
```

Inspect with `await client.run(run_id)` or request cancellation with
`await client.cancel(run_id)`. Both return dictionaries. The Rust client
owns HTTP connections and performs requests on Tokio. Transport errors and
HTTP failures raise `CtrlStepError` without response bodies or request URLs.

## Register a worker

In a separate worker process, bind an activity name to a trusted local
callback. Reuse the worker client across polls. The native receipt worker
in [examples/worker.rs](https://github.com/anvai-labs/ctrlstep/blob/main/examples/worker.rs) can handle the second task.

```python
from ctrlstep import ActivityContext, Client

async def review(ctx: ActivityContext) -> dict[str, int]:
    return {"reviewed": ctx.input["batch"]}

async def poll(base: str, worker_token: str) -> bool:
    worker = Client(base, worker_token)
    return await worker.run_one("review", review, heartbeat_seconds=0.5)
```

`run_one` returns `False` when idle and `True` after accepted success.
Callbacks receive the run ID, task ID, activity name, attempt number,
workflow input and accepted parent outputs keyed by task ID. Keep output
within the service's 8 KiB JSON limit. An ordinary callback exception
reports a generic failure and raises `CtrlStepError`. The service applies
the task's retry policy.

Choose a positive heartbeat interval well below the server's lease
duration. Callbacks must yield to asyncio and cooperate with cancellation.
Renewal failure cancels and drains the callback, discarding late output.
The SDK never retries a failed publication. Reconcile ambiguous outcomes
before replay and make side effects idempotent across server redelivery.

For manual control, `await worker.claim("review")` returns an opaque
`Lease` or `None`. Use that lease with `await worker.renew(lease)` and
exactly one of `await worker.resolve(lease, output=result)` or
`await worker.resolve(lease, error=public_message)`.

## Test the installed wheel

From the repository root with maturin on PATH and PostgreSQL installed,
run the following commands as a non-root user. Set `PG_BIN` if
`pg_config --bindir` does not point to the server programs.

```sh
cargo build --locked --bins --examples
scripts/python_smoke.sh
```

The script creates a disposable virtual environment, installs the wheel,
exercises worker cancellation and failure handling, and runs a Python
activity and a native worker against a disposable database. It reopens
the ledger after a service restart.
