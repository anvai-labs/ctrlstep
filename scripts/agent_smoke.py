"""Execute real framework workers against the public API. Use --all for the SDK review."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import json
import os
import secrets
import subprocess
import sys
from azurite import emulator
from smoke import ROOT, database, http, port, service

DEFAULT = ["victor", "langgraph", "crewai"]
EXTENDED = [
    "claude",
    "openai",
    "gemini",
    "agentcore",
    "azure",
    "dspy",
    "autogen",
    "pydanticai",
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true")
    parser.add_argument("frameworks", nargs="*", metavar="FRAMEWORK")
    args = parser.parse_args()
    frameworks = args.frameworks or (DEFAULT + EXTENDED if args.all else DEFAULT)
    if not set(frameworks) <= set(DEFAULT + EXTENDED) or len(set(frameworks)) != len(
        frameworks
    ):
        parser.error("choose distinct names from " + ", ".join(DEFAULT + EXTENDED))
    operator, worker = secrets.token_hex(24), secrets.token_hex(24)
    with database() as db, service(
        db, f"127.0.0.1:{port()}", operator, worker
    ) as base, (emulator() if "azure" in frameworks else nullcontext()) as azure_conn:
        graph = json.loads(
            (ROOT / "examples/agent_workflows/shipment.json").read_text()
        )
        graph["tasks"] = [{"id": f, "activity": "review-" + f} for f in frameworks] + [
            {"id": "report", "activity": "receipt", "needs": frameworks}
        ]
        if any(f in EXTENDED for f in frameworks):
            graph["key"] = "extended-sdk-review"
        run_id = http(base, "/v1/runs", operator, graph)["id"]
        env = dict(
            os.environ,
            CTRLSTEP_URL=base,
            CTRLSTEP_WORKER_TOKEN=worker,
            CREWAI_DISABLE_TELEMETRY="true",
            OTEL_SDK_DISABLED="true",
            LANGSMITH_TRACING="false",
            LITELLM_LOCAL_MODEL_COST_MAP="True",
            AWS_EC2_METADATA_DISABLED="true",
            OPENAI_AGENTS_DISABLE_TRACING="1",
        )
        if azure_conn:
            env["CTRLSTEP_AZURITE_CONNECTION"] = azure_conn

        def execute(framework):
            default = (
                env.get("SDK_PYTHON", sys.executable)
                if framework in EXTENDED
                else sys.executable
            )
            interpreter = env.get(framework.upper() + "_PYTHON", default)
            subprocess.run(
                [interpreter, ROOT / "examples/agent_workflows/worker.py", framework],
                env=env,
                check=True,
                timeout=90,
            )

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(execute, frameworks))
        subprocess.run(
            [
                ROOT / "target" / os.getenv("PROFILE", "debug") / "examples/worker",
                "--once",
            ],
            env=env,
            check=True,
            timeout=10,
        )
        run = http(base, "/v1/runs/" + run_id, operator)
        assert run["state"] == "succeeded", run
        receipt = next(t["output"] for t in run["tasks"] if t["id"] == "report")[
            "parents"
        ]
        for framework in frameworks:
            assert receipt[framework] == {
                "framework": framework,
                "rows": 4,
                "total": 80,
                "decision": "accept",
            }, receipt
        print(
            f"{len(receipt)} SDK activities → durable join:",
            json.dumps(receipt, sort_keys=True),
        )


if __name__ == "__main__":
    main()
