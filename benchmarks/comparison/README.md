# Workflow-engine comparison

This harness measures the time an application waits for a durable workflow result. It also records CPU time and PostgreSQL write-ahead log (WAL) bytes for that work. Compare the same row across engines. Each engine uses its public worker protocol and a separate Python worker process with eight activity slots.

## Measured outcome

At eight concurrent submissions, CtrlStep completed 433.7 one-activity workflows/s, compared with 91.6 for Hatchet Lite and 38.5 for Temporal. With two independent parents and a join, the corresponding rates were 226.8, 14.0 and 24.6. When each worker ran a real aggregate over the same 100,000-row managed table, the rates were 113.1, 61.4 and 35.8. The throughput advantage narrowed once all three performed the same database work. The managed p95 latencies were 77.5, 156.4 and 291.6 ms.

All 11,700 measured workflows returned the expected value. These observations support a throughput and latency advantage for the tested single-host configurations. Production cost and highly available deployments require their own measurements.

![Verified workflow throughput across three trials](results/throughput.png)

[All trial summaries and resource measurements](results/summary.md) · [Raw synthetic trials](results/2026-12-11.jsonl) · [Raw managed trials](results/2026-12-11-managed.jsonl)

## Workloads

| Workload | What is timed | Correctness check |
|---|---|---|
| One activity | Submit input `n`, execute one integer addition and return its result. | Every client receives `n + 1`. |
| Two parents and a join | Execute `n + 1` and `n + 2` independently. The third activity sums both parent outputs. | Every client receives `2n + 3`. |
| Managed table scan | Submit one activity that reads a published, immutable 100,000-row Iceberg table through pgdatalake's managed PostgreSQL table access method. All three workers run the same SQL. | Each activity verifies the row count and returns the column sum plus the per-run input. Trino verifies the fixture independently. |

The first two workloads isolate coordination overhead. The managed trial exercises a warm data path. Its worker uses a separate read-only SQL session from an eight-connection pool, verifies the table access method on first use and executes `SELECT count(*), sum(id) FROM ctrlstep_data.batch`. The fixture records the Iceberg snapshot before and after all trials. No activity writes during measurement.

## Experimental design

- Each engine gets a fresh coordinator, worker, PostgreSQL cluster and ordinary Docker volume for each trial. The client and worker communicate through loopback-published ports. Coordinators reach their PostgreSQL containers on a private bridge. The database image, filesystem, host and `max_connections=200` are shared experimental settings. The harness checks `fsync`, `synchronous_commit` and `full_page_writes` before timing.
- One engine runs at a time. Trial one runs CtrlStep, Hatchet and Temporal in that order. Each following trial moves the first engine to the end. Each synthetic cell runs 20 warmups followed by 200 verified runs. The client limits outstanding workflows to 1, 8 or 32 while worker capacity stays at eight. The managed cells use 20 warmups and 100 measured runs at concurrency eight.
- Timing starts before public submission and stops when the client observes the correct terminal result. All activities allow one attempt. Engine setup, workflow registration, the initial readiness run, before/after resource reads and fixture publication are outside the timed window. Each raw duration belongs to one workflow. A join contributes one completed run and three activity completions.
- CtrlStep submits the DAG with each request. Workers poll for leases, and clients poll run detail for terminal state, with 5 ms sleeps between empty reads. Hatchet pre-registers two DAGs and uses its asynchronous run-result listener. Temporal uses a registered workflow type, result handles, normal workflow tasks and durable remote activities. The timing includes the different work each implementation does to deliver the same externally visible result.
- The report uses the median of three independent trial statistics. Brackets show the lowest and highest observed throughput. p50/p95/p99 use nearest ranks within a trial. At 200 runs, a trial's p99 is sensitive to a few observations. Closed-loop throughput counts successfully verified results and includes the ramp-up and drain of each cell. This design does not measure open-loop overload.
- Cgroup v2 accounts for the coordinator and its ledger PostgreSQL. Linux process time accounts for the Python worker and client. The reported CPU/run sums all four. WAL bytes come from the difference between ledger insert positions across a cell. The memory figure samples both server cgroups at the end and includes file cache. Shared host services, deferred maintenance after the timed interval and the separate pgdatalake/Trino/object-store stack are outside these counters. A deployment cost estimate also needs reservation, storage, retention, replica, egress and support costs.
- The same host runs other services. Raw rows include the load averages at the start of each sample. Results apply to this warm, single-host, single-coordinator configuration and these payloads. The suite does not measure cold starts, multi-node failover, long-term retention, agent inference or an end-user SLO.

## Versions and deployment

| Component | Configuration |
|---|---|
| CtrlStep | Rust release build from engine revision `54f60f0`; the binary is mounted read-only in the same base image as PostgreSQL. |
| Hatchet | Hatchet Lite v0.123.4, PostgreSQL-backed queue and standard authenticated worker token. Lite is the upstream small-deployment option. Larger deployments can use different services, queues and tuning. |
| Temporal | Server and schema tools v1.32.3, PostgreSQL execution and visibility databases, one server process, four history shards and default dynamic settings. |
| SDKs | Python 3.12, Hatchet SDK 2.0.3, Temporal SDK 1.38.0, aiohttp 3.14.5 and psycopg 3.3.10. The measurement records the installed Python and SDK versions. |
| Host | AMD Ryzen 9 7950X, 16 logical CPUs available, x86-64 Linux on WSL2, Docker 29.1.3, cgroup v2 and Docker volumes on ext4. PostgreSQL 16.15, Linux 6.18.33.2 and Rust 1.100.0. Container image digests are pinned in the fixture and Python packages in the lockfile. |

[Hatchet Lite deployment](https://docs.hatchet.run/self-hosting/hatchet-lite) · [Hatchet architecture and deployment choices](https://docs.hatchet.run/v1/architecture-and-guarantees) · [Temporal small deployment](https://docs.temporal.io/self-hosted-guide/small-deployment) · [Pinned benchmark fixture](fixture.py)

## Reproduce

Run these commands from the repository root on Linux with a local Docker daemon on the same host, readable cgroup v2 counters, Rust and Python 3.12. Supply a new output path for each independent suite. The harness uses iproute2 to select an unused /28 from 10.203.0.0/16 and passes it explicitly to Docker. This pool excludes the reserved 192.168.1.0/24 LAN. The harness removes its uniquely named containers, disposable volumes and bridge on exit.

```sh
cargo build --release --locked --bin ctrlstep-server
uv venv --python 3.12 /tmp/ctrlstep-compare
uv pip sync --python /tmp/ctrlstep-compare/bin/python benchmarks/comparison/requirements.lock
/tmp/ctrlstep-compare/bin/python benchmarks/comparison/suite.py --out /tmp/ctrlstep-synthetic.jsonl
```

For the managed workload, start the pgdatalake fork's local Lakekeeper, SeaweedFS S3 and Trino fixture and install a build with the managed table access method. Set `PG_BIN` to that build's server binaries if they are outside the fixture's default location. The harness creates a temporary PostgreSQL cluster and a unique Iceberg namespace. It deletes both on normal exit. The credentials it reads belong to the local pgdatalake test fixture. The external fixture checkout for this capture was at revision `e60ad4f6`. [pgdatalake fixture instructions](https://github.com/anvai-labs/pgdatalake/blob/e60ad4f6ee38ace8356b195c5328b047543910f9/src/test/lakehouse/README.md)

```sh
/tmp/ctrlstep-compare/bin/python benchmarks/comparison/managed_fixture.py \
  --pgdatalake ../postgres --out /tmp/ctrlstep-managed.jsonl
python3 benchmarks/comparison/report.py /tmp/ctrlstep-synthetic.jsonl /tmp/ctrlstep-managed.jsonl
```

The report reads JSONL and uses the Python standard library. Pass `--plot /tmp/throughput.png` from an interpreter containing Matplotlib to regenerate the figure. The original native Rust benchmark times a different boundary through worker acknowledgement. Its measurements are documented separately. [Native benchmark](../../docs/validation.md)
