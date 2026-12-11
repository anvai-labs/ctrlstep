# Developer preview validation

The initial test run failed to compile because the graph API did not exist. The HTTP smoke then failed at service startup before the binary existed. The fixed-interval test returned HTTP 404 before the schedule routes were implemented. These contracts now run against the native binaries and a disposable PostgreSQL cluster.

| Exercise | Observed result |
|---|---|
| Graph validation | Accepted out-of-order fan-in. Rejected cycles, duplicate edges/IDs, missing parents and out-of-range retry budgets. |
| Concurrent submission and dispatch | Four submissions returned the same UUID. Two independent roots acquired distinct leases. The join waited. |
| Crash and recover | Replaced the server with a fresh process. The abandoned task reached attempt 2. Its original token returned 409. The join received 17 and 42 and returned 59. |
| Cancellation and retry | Retried a failed task after its delay, exhausted its budget and rejected a cancelled task's late result. |
| Browser | Selected a three-task run, verified its two edges, inspected a completed task’s output and history and disconnected the operator session. |
| Schedule outage | Stopped the scheduler across two intervals. Two replicas emitted one missed slot. Pause prevented dispatch and resume produced another run. |

## Framework shipment review

Eleven separately installed framework activities returned 4 rows, total 80 and decision `accept`. The Rust receipt worker joined all eleven task outputs. The AgentCore activity deployed a Python ZIP through AWS Emulator 1.0.1172 and checked three signed invocations, including empty and negative input. The Azure activity used Azurite for Blob, Queue and Table operations. Hosted model calls used local test responses where applicable. The framework guide lists the exact boundary for each worker. [Reproduce the review](../examples/agent_workflows/README.md)

## Comparative qualification

CtrlStep, Hatchet Lite and Temporal were measured on the same host with PostgreSQL durability enabled. Each submitted workflow had to return the correct result to its client. [Trial design](../benchmarks/comparison/README.md) · [Results by workload and concurrency](../benchmarks/comparison/results/summary.md)

## Local release benchmark

Three fresh databases, 1,000 one-step runs per trial, eight concurrent clients, one service process. PostgreSQL 19.0 ran with initdb durability defaults on the local filesystem. Native x86-64 Rust release binaries, Rust 1.100.0, Linux on WSL and an AMD Ryzen 9 7950X with 16 logical CPUs visible to the guest. Connections used loopback HTTP and a local PostgreSQL Unix socket. Each result was checked through the run-detail API. Start timing at first dispatch and stop after all completion acknowledgements. Untimed verification reads follow.

| Trial | Durable steps/s | Wall ms | p50 ms | p95 ms | p99 ms |
|---|---:|---:|---:|---:|---:|
| 1 | 660.1 | 1,514 | 9.85 | 25.94 | 32.43 |
| 2 | 667.9 | 1,497 | 10.15 | 22.00 | 25.87 |
| 3 | 665.9 | 1,501 | 9.82 | 24.73 | 28.31 |

Latency spans the submit call through the acknowledgement of the corresponding run's completion, including queueing. The handler returns a constant scalar. Networked storage, larger graphs, real activity time and multi-node failure can change these numbers. The pilot has no production latency SLO.

Reproduce with `cargo build --release --locked --bins --examples` and `python3 scripts/bench.py 1000 8`. Run the script three times to initialize a new database per trial.
