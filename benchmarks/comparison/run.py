"""Compare verified end-to-end workflow results, resource use and PostgreSQL writes."""

import argparse
import asyncio
import importlib
import json
import math
import os
import platform
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

from fixture import HERE, provision


def cgroup_cpu(group):
    fields = dict(
        line.split() for line in (group / "cpu.stat").read_text().splitlines()
    )
    return int(fields["usage_usec"])


def worker_cpu_ms(pid):
    """Linux per-process ticks, including subprocesses spawned by the worker SDK."""
    root = Path(f"/proc/{pid}")
    fields = (root / "stat").read_text().rsplit(")", 1)[1].split()
    ticks = sum(int(v) for v in fields[11:15])  # utime, stime, cutime, cstime
    children = set()
    for path in (root / "task").glob("*/children"):
        try:
            children.update(path.read_text().split())
        except FileNotFoundError:
            pass
    return 1000 * ticks / os.sysconf("SC_CLK_TCK") + sum(
        worker_cpu_ms(child) for child in children
    )


def wal_position(db):
    return int(
        db.execute(
            "SELECT pg_wal_lsn_diff(pg_current_wal_insert_lsn(),'0/0')"
        ).fetchone()[0]
    )


def percentile(values, p):
    return sorted(values)[math.ceil(len(values) * p) - 1]


async def batch(execute, shape, n, concurrency, offset):
    iterator = iter(range(offset, offset + n))
    samples = []

    async def lane():
        for value in iterator:
            start = time.perf_counter_ns()
            answer = await asyncio.wait_for(execute(shape, value), timeout=60)
            end = time.perf_counter_ns()
            expected = value + 1 if shape == "single" else 2 * value + 3
            if "BENCH_LAKE_DSN" in os.environ:
                expected = value + int(os.environ["BENCH_LAKE_SUM"])
            if answer != expected:
                raise ValueError(f"{shape}: got {answer!r}, expected {expected}")
            samples.append((end - start) / 1e6)

    start = time.perf_counter()
    await asyncio.gather(*(lane() for _ in range(concurrency)))
    return samples, time.perf_counter() - start


@contextmanager
def worker(engine, env, log):
    proc = subprocess.Popen(
        [sys.executable, str(HERE / "worker.py"), engine],
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    try:
        yield proc
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()


async def measure(args):
    with provision(args.engine) as (settings, db, groups):
        os.environ.update(settings)
        module = importlib.import_module(args.engine + "_case")
        durability = dict(
            db.execute(
                "SELECT name,setting FROM pg_settings WHERE name IN ('fsync','synchronous_commit','full_page_writes','server_version')"
            ).fetchall()
        )
        if any(
            durability[k] != "on"
            for k in ("fsync", "synchronous_commit", "full_page_writes")
        ):
            raise RuntimeError(durability)
        with tempfile.TemporaryFile(mode="w+") as log, worker(
            args.engine, os.environ.copy(), log
        ) as proc:
            async with module.client() as execute:
                # Registration and transport initialization are outside the timing window.
                deadline = time.monotonic() + 75
                while True:
                    if proc.poll() is not None:
                        log.seek(0)
                        print(log.read()[-3500:], file=sys.stderr)
                        raise RuntimeError("worker exited during registration")
                    try:
                        await batch(execute, "single", 1, 1, 1)
                        break
                    except Exception:
                        if time.monotonic() >= deadline:
                            raise
                        await asyncio.sleep(0.5)
                for shape in args.shapes:
                    for concurrency in args.concurrency:
                        await batch(execute, shape, args.warmup, concurrency, 100)
                        start_cpu = [cgroup_cpu(g) for g in groups]
                        start_wal = wal_position(db)
                        worker_start = worker_cpu_ms(proc.pid)
                        client_start = time.process_time()
                        load = os.getloadavg()
                        samples, elapsed = await batch(
                            execute, shape, args.runs, concurrency, 10000
                        )
                        client_ms = (time.process_time() - client_start) * 1000
                        worker_ms = worker_cpu_ms(proc.pid) - worker_start
                        wal = wal_position(db) - start_wal
                        cpu_ms = [
                            (cgroup_cpu(g) - s) / 1000
                            for g, s in zip(groups, start_cpu, strict=True)
                        ]
                        steps = 1 if shape == "single" else 3
                        row = {
                            "engine": args.engine,
                            "trial": args.trial,
                            "shape": shape,
                            "concurrency": concurrency,
                            "runs": len(samples),
                            "steps": steps * len(samples),
                            "warmup": args.warmup,
                            "elapsed_s": elapsed,
                            "verified_runs_per_second": len(samples) / elapsed,
                            "p50_ms": percentile(samples, 0.50),
                            "p95_ms": percentile(samples, 0.95),
                            "p99_ms": percentile(samples, 0.99),
                            "worker_cpu_ms": worker_ms,
                            "client_cpu_ms": client_ms,
                            "host_load_start": load,
                            "database_cpu_ms": cpu_ms[0],
                            "coordinator_cpu_ms": cpu_ms[1],
                            "wal_bytes": wal,
                            "database_memory_bytes_end": int(
                                (groups[0] / "memory.current").read_text()
                            ),
                            "coordinator_memory_bytes_end": int(
                                (groups[1] / "memory.current").read_text()
                            ),
                            "postgres": durability,
                            "platform": platform.platform(),
                            "python": platform.python_version(),
                            "sdk": {
                                name: version(name)
                                for name in ("temporalio", "hatchet-sdk", "aiohttp")
                            },
                            "measured_at": datetime.now(UTC).isoformat(),
                            "latency_ms": [round(x, 4) for x in samples],
                        }
                        if "BENCH_LAKE_DSN" in os.environ:
                            row["managed_table"] = {
                                "rows": int(os.environ["BENCH_LAKE_ROWS"]),
                                "sum": int(os.environ["BENCH_LAKE_SUM"]),
                                "snapshot": os.environ["BENCH_LAKE_SNAPSHOT"],
                            }
                        with args.out.open("a") as output:
                            print(json.dumps(row, separators=(",", ":")), file=output)
                        print(
                            f"{args.engine} {shape} c{concurrency}: {len(samples)/elapsed:.2f} verified runs/s",
                            flush=True,
                        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("engine", choices=["ctrlstep", "temporal", "hatchet"])
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--trial", type=int, default=1)
    p.add_argument("--runs", type=int, default=200)
    p.add_argument("--warmup", type=int, default=20)
    p.add_argument("--concurrency", nargs="+", type=int, default=[1, 8])
    p.add_argument(
        "--shapes", nargs="+", choices=["single", "join"], default=["single", "join"]
    )
    args = p.parse_args()
    if min(args.runs, args.warmup, *args.concurrency) < 1:
        p.error("counts must be positive")
    if "BENCH_LAKE_DSN" in os.environ and args.shapes != ["single"]:
        p.error("the managed workload requires --shapes single")
    asyncio.run(measure(args))
