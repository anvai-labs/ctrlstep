# CtrlStep

CtrlStep runs dependency graphs on native workers and remembers what happened in PostgreSQL. Submit a JSON workflow, run activities in separate processes, and inspect the result over HTTP or through the Rust client. The engine supports fan-out, joins, durable retries, renewable worker leases, cancellation, one-shot delays and recurring fixed intervals.

[Launch memo and FAQ](docs/launch.md) · [Use cases and roadmap](docs/product.md) · [Architecture, diagrams and HTTP contract](docs/design.md)

## Rust packages

For an in-process scheduler, depend directly on `ctrlstep-graph`. The
graph and finite claims need no service, async runtime or database.

On this branch the HTTP client can use `default-features = false` to
exclude the server and its database driver. The Python binding selects
this build. The published 0.0.3 client predates that split. Installing
the 0.0.3 wheel and running local workflows already work without a
database. The default Cargo installation still builds the server.

| Package | Use it for |
| --- | --- |
| [ctrlstep-graph](crates/ctrlstep-graph/README.md) | Dependency validation and in-memory completion barriers with only the Rust standard library |
| ctrlstep | Durable workflows, PostgreSQL storage, the HTTP client and the server binary |

Pin the package you need. The graph library leaves scheduling, capacity,
retry policy and persistence to the host. See the [release guide](docs/releases.md).

```toml
[dependencies]
ctrlstep-graph = "=0.0.3"
```

## Python SDK

Install `python -m pip install ctrlstep==0.0.3` on a supported CPython 3.12+
platform. The [same wheel](bindings/python/README.md) provides native
`Frontier` and `Morsels`, async `run_local` and the durable service `Client`.
Only the service client requires a running server.

## Inspect a run

Open [the local inspector](http://127.0.0.1:7842/ui) while the service is running, enter the operator token and select a run. The inspector draws the dependency graph, labels every task with its state and attempt number, and shows task output and history when you select a node. Refresh to load current state. The token lives in browser memory until disconnect or reload.

![Standalone run inspector with two parents feeding a receipt task](docs/run-inspector.png)

[Comparison with Temporal, Airflow and agent runtimes](docs/comparison.md) · [Eleven runnable SDK examples](examples/agent_workflows/README.md) · [Identity model](docs/identifiers.md)

## Run the demo

Install stable Rust, Python 3.12 or later and PostgreSQL server tools. Use a normal OS user with permission to run `initdb`. The smoke starts a disposable local database, restarts the server and checks recovery. If `pg_config --bindir` points at a client-only installation, set `PG_BIN` to the directory containing `initdb` and `pg_ctl`.

```sh
cargo build --locked --bins --examples
python3 scripts/smoke.py
python3 scripts/schedules.py
```

The first smoke runs a delayed diamond graph, races four submitters and claimers, abandons a lease and restarts the service. The join verifies outputs from both parents. It also exercises error retries and run cancellation. The second smoke starts two schedulers against the same database after an outage.

## Run a service and worker

Supply a dedicated PostgreSQL database accessible to the service role. On startup the server initializes its tables. Keep the database durable and terminate TLS before exposing the service beyond loopback.

```sh
export DATABASE_URL='postgresql://localhost/ctrlstep'
export CTRLSTEP_URL='http://127.0.0.1:7842'
export CTRLSTEP_OPERATOR_TOKEN="$(openssl rand -hex 32)"
export CTRLSTEP_WORKER_TOKEN="$(openssl rand -hex 32)"
cargo build --release --locked --bins --examples
target/release/ctrlstep-server &
target/release/examples/worker &
curl --fail-with-body -sS "$CTRLSTEP_URL/v1/runs" \
  -H "Authorization: Bearer $CTRLSTEP_OPERATOR_TOKEN" \
  -H 'Content-Type: application/json' --data-binary @examples/check.json
```

Repeat the request to recover the same run ID. Inspect it with `GET /v1/runs/{id}`. The example worker services the `receipt` activity until stopped. Each worker process handles one lease at a time. Start more workers to make independent tasks execute concurrently. A lost lease can redeliver an activity. Use the stable run ID and task ID to deduplicate external effects.

For a recurring run, post `{"every_seconds":60,"workflow":...}` to `/v1/schedules`, replacing the ellipsis with the example graph. The template key names the schedule. On restart a scheduler emits the latest missed slot. Pause or resume using the schedule ID. The full API and transition rules are in the [design](docs/design.md).

## Rust SDK

`ctrlstep::Client` pools HTTP connections. Create one client for a submitter or worker and share its clones across tasks. Give each process only the credential it needs. Use `ctrlstep = "=0.0.3"` for the workflow API. The working [activity host](examples/worker.rs) demonstrates claiming, heartbeat renewal, result reporting and a fixed SQL activity for pgdatalake. The [benchmark](examples/benchmark.rs) demonstrates concurrent submission and result verification.

```rust
use ctrlstep::{Client, Workflow};

async fn submit(url: &str, token: String) -> anyhow::Result<()> {
    let operator = Client::new(url, token)?;
    let workflow: Workflow = serde_json::from_str(include_str!("check.json"))?;
    let id = operator.submit(&workflow).await?;
    println!("{}", operator.run(id).await?);
    Ok(())
}
```

## Data and limits

Use integers between `-2^63` and `2^64 - 1` inclusive and finite floats with
absolute value below `2^53`. Larger floats can expand to different integers
in PostgreSQL JSONB. Send opaque identifiers and exact decimals as strings.
The service rejects out-of-range values in nested inputs and outputs.


The execution ledger uses ordinary PostgreSQL tables. Workers can read analytical payloads through pgdatalake managed tables whose data lives in object storage. The optional `lake-count` worker requires a separate `CTRLSTEP_LAKE_URL` and operator-supplied `CTRLSTEP_DATASET`. It accepts a fixed managed relation named `ctrlstep_data.batch` and returns its row count. Give that role SELECT access and a read mapping. Keep the enrolled batch immutable across retries. The dataset label identifies the operator's enrollment and the engine does not enforce an Iceberg snapshot pin.

An operator can list the latest 50 runs and inspect full history by ID. The server accepts at most 64 tasks per run, 8 attempts per task, 64 KiB per HTTP command, 8 KiB of JSON output per task, and 2 KiB of error text. A single trust domain shares one engine. For separate tenants provision isolated credentials, workers and databases. The OSS engine is independently usable under Apache-2.0.

## Benchmark and validation

The three-engine comparison measures client-observed throughput, p50/p95/p99 latency, CPU and PostgreSQL WAL on one host. It includes a managed-table scan and a fan-in workflow. [Comparison with Hatchet Lite and Temporal](benchmarks/comparison/README.md) · [Results](benchmarks/comparison/results/summary.md)

```sh
cargo fmt --check
cargo clippy --all-targets --locked -- -D warnings
cargo test --all-targets --locked
cargo build --release --locked --bins --examples
python3 scripts/bench.py 500 8
```

The benchmark creates a fresh database with PostgreSQL durability defaults. The timer includes native client submission, worker claim and accepted completion, with the service and workers on loopback. It prints throughput and per-run p50/p95/p99 latency and verifies every terminal state after timing. Compare results at the same concurrency, on the same storage and with the same database settings. [Preview measurements](docs/validation.md)
