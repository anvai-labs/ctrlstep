"""Run one fixed, provider-free framework activity using the worker HTTP API."""

import argparse
import importlib
import json
import os
import threading
import time
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def post(path, data):
    req = urllib.request.Request(
        os.environ["CTRLSTEP_URL"].rstrip("/") + "/v1/" + path,
        data=json.dumps(data).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + os.environ["CTRLSTEP_WORKER_TOKEN"],
        },
    )
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=8) as response:
        return json.load(response)


def run_one(framework):
    run = importlib.import_module(framework + "_review").run
    while (lease := post("claim", {"activity": "review-" + framework})) is None:
        time.sleep(0.1)
    identity = {k: lease[k] for k in ("run_id", "task", "token")}
    finished = threading.Event()
    lost = threading.Event()

    def renew():
        while not finished.wait(0.5):
            try:
                post("renew", identity)
            except OSError:
                lost.set()
                return

    heartbeat = threading.Thread(target=renew, daemon=True)
    heartbeat.start()
    failure = None
    try:
        result = run({"quantities": lease["input"]["quantities"]})
        output = {k: result[k] for k in ("rows", "total", "decision")}
        outcome = {"status": "success", "output": {"framework": framework, **output}}
    except Exception as error:
        outcome = {
            "status": "failure",
            "error": "review failed: " + type(error).__name__,
        }
        failure = error
    finally:
        finished.set()
        heartbeat.join()
    if lost.is_set():
        raise RuntimeError("lease renewal failed; task will be redelivered")
    post("resolve", {**identity, "outcome": outcome})
    if failure is not None:
        raise failure


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "framework",
        choices=[
            "victor",
            "langgraph",
            "crewai",
            "claude",
            "openai",
            "gemini",
            "agentcore",
            "azure",
            "dspy",
            "autogen",
            "pydanticai",
        ],
    )
    run_one(parser.parse_args().framework)
