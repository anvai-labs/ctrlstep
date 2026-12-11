# Developer preview validation

The initial test run failed to compile because the graph API did not exist. The HTTP smoke then failed at service startup before the binary existed. The fixed-interval test returned HTTP 404 before the schedule routes were implemented. These contracts now run against the native binaries and a disposable PostgreSQL cluster.

| Exercise | Observed result |
|---|---|
| Graph validation | Accepted out-of-order fan-in. Rejected cycles, duplicate edges/IDs, missing parents and out-of-range retry budgets. |
| Concurrent submission and dispatch | Four submissions returned the same UUID. Two independent roots acquired distinct leases. The join waited. |
| Crash and recover | Replaced the server with a fresh process. The abandoned task reached attempt 2. Its original token returned 409. The join received 17 and 42 and returned 59. |
| Cancellation and retry | Retried a failed task after its delay, exhausted its budget and rejected a cancelled task's late result. |
| Schedule outage | Stopped the scheduler across two intervals. Two replicas emitted one missed slot. Pause prevented dispatch and resume produced another run. |

## Local release benchmark

Three fresh databases, 1,000 one-step runs per trial, eight concurrent clients, one service process. PostgreSQL 19.0 ran with initdb durability defaults on the local filesystem. Native x86-64 Rust release binaries, Rust 1.100.0, Linux on WSL and an AMD Ryzen 9 7950X with 16 logical CPUs visible to the guest. Connections used loopback HTTP and a local PostgreSQL Unix socket. Each result was checked through the run-detail API. Start timing at first dispatch and stop after all completion acknowledgements. Untimed verification reads follow.

| Trial | Durable steps/s | Wall ms | p50 ms | p95 ms | p99 ms |
|---|---:|---:|---:|---:|---:|
| 1 | 613.5 | 1,629 | 12.88 | 15.61 | 16.90 |
| 2 | 749.9 | 1,333 | 10.14 | 12.60 | 16.57 |
| 3 | 750.3 | 1,332 | 10.08 | 13.05 | 15.98 |

Latency spans the submit call through the acknowledgement of the corresponding run's completion, including queueing. The handler returns a constant scalar. Networked storage, larger graphs, real activity time and multi-node failure can change these numbers. The pilot has no production latency SLO.

Reproduce with `cargo build --release --locked --bins --examples` and `python3 scripts/bench.py 1000 8`. Run the script three times to initialize a new database per trial.
