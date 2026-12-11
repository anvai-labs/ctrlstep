"""Validate the captured measurements and regenerate Markdown tables and an optional chart."""

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import median

ENGINES = ("ctrlstep", "hatchet", "temporal")
TITLES = {"ctrlstep": "CtrlStep", "hatchet": "Hatchet Lite", "temporal": "Temporal"}
SHAPES = {
    "single": "One activity",
    "join": "Two parents and a join",
    "managed": "Managed table scan",
}


def load(files):
    groups = defaultdict(list)
    nonces = set()
    for file in files:
        for line in file.read_text().splitlines():
            r = json.loads(line)
            shape = "managed" if "managed_table" in r else r["shape"]
            key = (shape, r["concurrency"], r["engine"])
            nonce = (*key, r["trial"])
            if nonce in nonces:
                raise ValueError(f"duplicate measurement {nonce}")
            nonces.add(nonce)
            times = sorted(r["latency_ms"])
            if len(times) != r["runs"] or r["elapsed_s"] <= 0 or times[0] <= 0:
                raise ValueError(f"incomplete duration samples {nonce}")
            if r["steps"] != len(times) * (3 if shape == "join" else 1):
                raise ValueError(nonce)
            for p in [50, 95, 99]:
                if not math.isclose(
                    times[math.ceil(p * len(times) / 100) - 1],
                    r[f"p{p}_ms"],
                    abs_tol=0.0001,
                ):
                    raise ValueError(f"inconsistent p{p} {nonce}")
            if not math.isclose(
                r["verified_runs_per_second"] * r["elapsed_s"], len(times)
            ):
                raise ValueError(nonce)
            if not all(
                r["postgres"][k] == "on"
                for k in ("fsync", "synchronous_commit", "full_page_writes")
            ):
                raise ValueError(nonce)
            groups[key].append(r)
    expected = {
        (shape, c, e)
        for shape in ("single", "join")
        for c in (1, 8, 32)
        for e in ENGINES
    }
    keys = set(groups)
    if (
        any(k[0] != "managed" for k in keys)
        and {k for k in keys if k[0] != "managed"} != expected
    ):
        raise ValueError("incomplete synthetic benchmark matrix")
    if any(k[0] == "managed" for k in keys):
        if {k for k in keys if k[0] == "managed"} != {
            ("managed", 8, e) for e in ENGINES
        }:
            raise ValueError("incomplete managed-table benchmark matrix")
        fixtures = {
            tuple(sorted(r["managed_table"].items()))
            for k in keys
            if k[0] == "managed"
            for r in groups[k]
        }
        if len(fixtures) != 1:
            raise ValueError("managed trials observed different fixture identities")
    return groups


def summarize(groups):
    rows = []
    for shape, c, engine in sorted(
        groups, key=lambda k: (list(SHAPES).index(k[0]), k[1], ENGINES.index(k[2]))
    ):
        trials = groups[shape, c, engine]
        if {r["trial"] for r in trials} != {1, 2, 3}:
            raise ValueError(f"need three trials for {shape}/{c}/{engine}")
        peers = [groups[shape, c, e] for e in ENGINES]
        if (
            not all(len(p) == 3 for p in peers)
            or len({r["runs"] for p in peers for r in p}) != 1
        ):
            raise ValueError(f"unmatched comparison {shape}/{c}")
        rates = [r["verified_runs_per_second"] for r in trials]
        cpu_keys = (
            "coordinator_cpu_ms",
            "database_cpu_ms",
            "worker_cpu_ms",
            "client_cpu_ms",
        )
        rows.append(
            {
                "shape": shape,
                "c": c,
                "engine": engine,
                "rate": median(rates),
                "low": min(rates),
                "high": max(rates),
                "p50": median(r["p50_ms"] for r in trials),
                "p95": median(r["p95_ms"] for r in trials),
                "p99": median(r["p99_ms"] for r in trials),
                "cpu": median(sum(r[k] for k in cpu_keys) / r["runs"] for r in trials),
                "wal": median(r["wal_bytes"] / r["runs"] / 1024 for r in trials),
                "mem": median(
                    (r["coordinator_memory_bytes_end"] + r["database_memory_bytes_end"])
                    / 2**20
                    for r in trials
                ),
            }
        )
    return rows


def markdown(rows):
    lines = [
        "# Comparison measurements",
        "",
        "Each value is the median of three trials. The bracketed interval is the observed throughput range. Latency percentiles are computed within each trial. CPU includes the coordinator, ledger database, Python worker and submitting client. WAL is the workflow ledger’s write-ahead log. Memory is the end-of-cell sum for the coordinator and ledger cgroups, including their cached pages.",
        "",
    ]
    for shape, label in SHAPES.items():
        subset = [r for r in rows if r["shape"] == shape]
        if not subset:
            continue
        lines.extend(
            [
                f"## {label}",
                "",
                "| Concurrent runs | Engine | Verified runs/s [min–max] | p50 ms | p95 ms | p99 ms | CPU ms/run | WAL KiB/run | End memory MiB |",
                "|---:|---|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for r in subset:
            lines.append(
                f'| {r["c"]} | {TITLES[r["engine"]]} | {r["rate"]:.1f} [{r["low"]:.1f}–{r["high"]:.1f}] | {r["p50"]:.1f} | {r["p95"]:.1f} | {r["p99"]:.1f} | {r["cpu"]:.2f} | {r["wal"]:.1f} | {r["mem"]:.0f} |'
            )
        lines.append("")
    return "\n".join(lines).rstrip()


def plot(rows, out):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    selected = [shape for shape in SHAPES if any(r["shape"] == shape for r in rows)]
    fig, axes = plt.subplots(
        1,
        len(selected),
        figsize=(4.1 * len(selected), 4.6),
        layout="constrained",
        sharey=True,
        squeeze=False,
    )
    for ax, shape in zip(axes[0], selected, strict=True):
        for i, (engine, color, marker) in enumerate(
            zip(
                ENGINES, ("#087966", "#8552a0", "#a55716"), ("o", "s", "^"), strict=True
            )
        ):
            series = [r for r in rows if r["shape"] == shape and r["engine"] == engine]
            x = [i] if shape == "managed" else [r["c"] for r in series]
            ax.errorbar(
                x,
                [r["rate"] for r in series],
                yerr=[
                    [r["rate"] - r["low"] for r in series],
                    [r["high"] - r["rate"] for r in series],
                ],
                color=color,
                label=TITLES[engine],
                marker=marker,
                capsize=4,
                lw=2,
            )
        if shape == "managed":
            ax.set_xticks(range(3), ["CtrlStep", "Hatchet Lite", "Temporal"])
            ax.set_xlim(-0.45, 2.45)
            ax.set_xlabel("8 concurrent workflow submissions")
        else:
            ax.set_xscale("log", base=2)
            ax.set_xticks([1, 8, 32], ["1", "8", "32"])
            ax.set_xlabel("Concurrent workflow submissions")
        ax.set_yscale("log")
        ax.set_title(SHAPES[shape])
        ax.grid(axis="y", alpha=0.22, which="both")
    axes[0, 0].set_ylabel("Verified completed workflows/s · log scale")
    axes[0, 0].legend(frameon=False)
    fig.suptitle(
        "Durable PostgreSQL workflows on one host\nMedian and observed range across three trials"
    )
    fig.savefig(out, dpi=165)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("files", type=Path, nargs="+")
    p.add_argument("--plot", type=Path)
    args = p.parse_args()
    rows = summarize(load(args.files))
    print(markdown(rows))
    if args.plot:
        plot(rows, args.plot)
