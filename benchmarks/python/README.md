# Installed SDK comparison

Measure the public installed wheel against optimized Rust on the same
Linux runner, using the same commit, graph, claim boundaries, input and
expected results. Compare a dependency barrier, a partially filled final
morsel and a single-slot local workflow with immediate callbacks.
Reject missing results or mismatched work before comparing timings.

The Rust reference runs in process for each timed batch. Python reuses
one event loop. Exclude process startup, imports, event loop creation,
PostgreSQL and network latency. Include compilation of the topology, task
acceptance, JSON handling and callback scheduling where applicable.
The local ratio measures the cost of the full async Python API over a
direct native traversal with the same output. It cannot isolate FFI cost
or predict throughput for handlers that perform real work.

Use warmup followed by alternating paired batches. Pin the workload,
sample count and a ceiling on each median Python/Rust ratio. Save both
sides and all raw samples even when a ceiling fails. Shared runners are
noisy so treat the gate as protection against large regressions. A common
slowdown in both implementations requires inspection of absolute timings.

Initial guardrails are 10x for the 16-node barrier, 24x for 129 claims
and 120x for a 16-task local workflow. These intentionally broad ceilings
allow different CPython versions and CPU models. Each claim crosses the
language boundary four times. Keep fine-grained CPU loops in native code
and give Python callbacks meaningful batches. Reconsider thresholds only
with paired receipts. The durable client has a separate PostgreSQL smoke
test. These measurements make no HTTP latency claim.

From a clean checkout with the release wheel installed, run

```sh
cargo build --release --locked --manifest-path bindings/python/Cargo.toml --example native_baseline
python -I -m unittest discover -s benchmarks/python
python -I benchmarks/python/compare.py bindings/python/target/release/examples/native_baseline
```
