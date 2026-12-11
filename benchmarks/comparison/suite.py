"""Rotate engine order and isolate every measured trial in a new process and database."""

import argparse
import os
import subprocess
import sys
from pathlib import Path


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--runs", type=int, default=200)
    p.add_argument("--warmup", type=int, default=20)
    p.add_argument("--trials", type=int, default=3)
    p.add_argument(
        "--managed",
        action="store_true",
        help="run the immutable table workload at concurrency eight",
    )
    args = p.parse_args()
    if args.managed != ("BENCH_LAKE_DSN" in os.environ):
        p.error(
            "use managed_fixture.py or supply the managed table settings with --managed"
        )
    workload_args = (
        ["--concurrency", "8", "--shapes", "single"]
        if args.managed
        else ["--concurrency", "1", "8", "32"]
    )
    if min(args.runs, args.warmup, args.trials) < 1:
        p.error("counts must be positive")
    # Raw rows are append-only. Never mix a new suite into a previous measurement.
    with args.out.open("x"):
        pass
    engines = ["ctrlstep", "hatchet", "temporal"]
    for t in range(args.trials):
        offset = t % len(engines)
        for name in engines[offset:] + engines[:offset]:
            print(f"trial {t+1}: {name}", flush=True)
            subprocess.run(
                [
                    sys.executable,
                    Path(__file__).with_name("run.py"),
                    name,
                    "--trial",
                    str(t + 1),
                    "--runs",
                    str(args.runs),
                    "--warmup",
                    str(args.warmup),
                    *workload_args,
                    "--out",
                    args.out,
                ],
                check=True,
            )


if __name__ == "__main__":
    main()
