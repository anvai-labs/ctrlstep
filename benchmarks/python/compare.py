"""Paired, same-runner release wheel and optimized Rust comparison."""

import asyncio
import json
import platform
import statistics
import subprocess
import sys
import time
from collections import deque
from importlib.metadata import version

# Iterations per timed batch and maximum paired median ratio.
CASES = {"frontier": (2000, 10), "claims": (1000, 24), "local": (250, 120)}


def summarize(samples, limit):
    if len(samples) != 9 or any(min(r, p) <= 0 for r, p in samples):
        raise ValueError("expected nine positive paired samples")
    ratio = statistics.median(p / r for r, p in samples)
    return {
        "ratio": ratio,
        "limit": limit,
        "passed": ratio <= limit,
        "rust_python_ns_per_iteration": samples,
    }


def spec():
    tasks = [{"id": f"t{i}", "activity": "count", "max_attempts": 1} for i in range(16)]
    for t in tasks[1:15]:
        t["needs"] = ["t0"]
    tasks[-1]["needs"] = [t["id"] for t in tasks[1:15]]
    return {"key": "bench", "name": "join", "version": "v1", "tasks": tasks}


async def measure(exe, name, count, limit):
    from ctrlstep import Frontier, Morsels, run_local

    workflow = spec()
    document = json.dumps(workflow, separators=(",", ":"))
    nodes = [(t["id"], t.get("needs", [])) for t in workflow["tasks"]]

    def frontier():
        run = Frontier(nodes)
        queue = deque(run.ready())
        digest = 0
        while queue:
            i = queue.popleft()
            digest = 31 * digest % 1_000_003 + i + 1
            queue.extend(run.succeed(i))
        return digest

    def claims():
        work = Morsels(4097, grain=32, width=1)
        digest = 0
        while (claim := work.try_claim()) is not None:
            digest += claim.start * 3 + claim.stop
            claim.finish()
        return digest

    async def activity(ctx):
        return 1 + sum(ctx.parents.values())

    async def python():
        total = 0
        start = time.perf_counter_ns()
        for _ in range(count):
            if name == "local":
                result = await run_local(workflow, {"count": activity})
                total += sum(result.values())
            else:
                total += frontier() if name == "frontier" else claims()
        return time.perf_counter_ns() - start, total

    def rust():
        out = subprocess.check_output(
            [exe, name, str(count)], input=document, text=True, timeout=60
        )
        return tuple(map(int, out.split()))

    samples = []
    for i in range(10):
        if i % 2:
            p, r = await python(), rust()
        else:
            r, p = rust(), await python()
        if r[1] != p[1] or r[1] <= 0:
            raise ValueError(f"{name} output mismatch {r[1]} vs {p[1]}")
        if i:
            samples.append((r[0] / count, p[0] / count))
    return dict(summarize(samples, limit), iterations=count, checksum=r[1])


async def main(exe):
    cases = {k: await measure(exe, k, *v) for k, v in CASES.items()}
    print(
        json.dumps(
            {
                "python": platform.python_version(),
                "wheel": version("ctrlstep"),
                "platform": platform.platform(),
                "cases": cases,
            },
            indent=2,
        )
    )
    return int(not all(v["passed"] for v in cases.values()))


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1])))
