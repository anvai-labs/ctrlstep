#!/usr/bin/env python3
"""Run against a disposable PostgreSQL cluster. Requires built service and worker."""

import concurrent.futures
import contextlib
import json
import os
import secrets
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def http(base, path, token="", body=None, status=200):
    request = urllib.request.Request(
        base + path,
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
        },
        data=json.dumps(body).encode() if body is not None else None,
    )
    try:
        response = urllib.request.urlopen(request, timeout=8)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        data = response.read()
        assert response.status == status, (path, response.status, data)
        return json.loads(data) if data else None


@contextlib.contextmanager
def database():
    pg_bin = Path(
        os.environ.get("PG_BIN")
        or subprocess.check_output(["pg_config", "--bindir"], text=True).strip()
    )
    with tempfile.TemporaryDirectory(prefix="workflow-") as tmp:
        data = str(Path(tmp) / "db")
        subprocess.run(
            [
                pg_bin / "initdb",
                "-A",
                "trust",
                "-U",
                "postgres",
                "--no-locale",
                "--encoding=UTF8",
                "-D",
                data,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        subprocess.run(
            [
                pg_bin / "pg_ctl",
                "-D",
                data,
                "-l",
                tmp + "/pg.log",
                "-o",
                f"-k {tmp} -c listen_addresses=''",
                "-w",
                "start",
            ],
            check=True,
        )
        try:
            yield f"postgresql://postgres@localhost/postgres?host={quote(tmp, safe='')}"
        finally:
            subprocess.run(
                [pg_bin / "pg_ctl", "-D", data, "-m", "immediate", "-w", "stop"],
                check=True,
            )


@contextlib.contextmanager
def service(dsn, listen, operator, worker):
    env = dict(
        os.environ,
        DATABASE_URL=dsn,
        CTRLSTEP_LISTEN=listen,
        CTRLSTEP_OPERATOR_TOKEN=operator,
        CTRLSTEP_WORKER_TOKEN=worker,
        CTRLSTEP_LEASE_SECONDS="2",
    )
    binary = ROOT / "target" / os.getenv("PROFILE", "debug") / "ctrlstep-server"
    process = subprocess.Popen([binary], env=env)
    base = "http://" + listen
    try:
        for _ in range(150):
            if process.poll() is not None:
                raise RuntimeError(f"server exited {process.returncode}")
            try:
                http(base, "/healthz")
                break
            except (urllib.error.URLError, ConnectionError):
                time.sleep(0.04)
        else:
            raise TimeoutError("server startup")
        yield base
    finally:
        process.terminate()
        process.wait(timeout=10)


def workflow(key, tasks, **options):
    return dict(
        key=key,
        name="daily-check",
        version="v1",
        input={"batch": 42},
        tasks=tasks,
        **options,
    )


def smoke():
    op, wk = secrets.token_hex(20), secrets.token_hex(20)
    listen = f"127.0.0.1:{port()}"
    tasks = [
        {"id": "left", "activity": "check"},
        {"id": "right", "activity": "check"},
        {"id": "join", "activity": "join", "needs": ["left", "right"]},
    ]
    with database() as dsn:

        def claim(activity):
            return http(base, "/v1/claim", wk, {"activity": activity})

        def evidence(lease, outcome, status=200):
            identity = {k: lease[k] for k in ("run_id", "task", "token")}
            return http(
                base, "/v1/resolve", wk, {**identity, "outcome": outcome}, status
            )

        with service(dsn, listen, op, wk) as base:
            http(base, "/v1/runs", wk, status=401)
            http(base, "/v1/claim", op, {"activity": "check"}, 401)
            http(
                base,
                "/v1/runs",
                op,
                workflow("invalid", [{"id": "x", "activity": "x", "needs": ["x"]}]),
                400,
            )
            http(base, "/v1/runs", op, workflow("cs-slot-fake", tasks), 400)
            assert http(base, "/v1/runs", op)["runs"] == []
            graph = workflow("diamond", tasks, delay_seconds=1)
            for unsafe in [1.2345678901234568e18, -float(2**53), 2**64]:
                http(base, "/v1/runs", op, dict(graph, input={"ids": [unsafe]}), 400)
            graph["input"] = {"fraction": 9 / 37}
            with concurrent.futures.ThreadPoolExecutor(4) as pool:
                ids = list(
                    pool.map(
                        lambda _: http(base, "/v1/runs", op, graph)["id"], range(4)
                    )
                )
            assert len(set(ids)) == 1
            rid = ids[0]
            assert uuid.UUID(rid).version == 7
            http(base, "/v1/runs", op, dict(graph, version="v2"), 409)
            # Adjacent floats used to round to the same submission.
            neighbor = dict(graph, input={"fraction": 0.24324324324324328})
            http(base, "/v1/runs", op, neighbor, 409)
            assert claim("check") is None
            time.sleep(1.05)
            with concurrent.futures.ThreadPoolExecutor(4) as pool:
                leases = [x for x in pool.map(claim, ["check"] * 4) if x]
            # SKIP LOCKED can give simultaneous idle polls while one run is locked.
            while (other := claim("check")) is not None:
                leases.append(other)
            assert len(leases) == 2 and len({x["task"] for x in leases}) == 2
            assert claim("join") is None
            lost, finished = leases
            assert lost["input"] == graph["input"]
            evidence(
                finished, {"status": "success", "output": [1.2345678901234568e18]}, 400
            )
            evidence(finished, {"status": "success", "output": 17})
        # A new process sees the same ledger; let the abandoned attempt expire.
        with service(dsn, listen, op, wk) as base:
            time.sleep(2.1)
            for _ in range(60):
                retry = claim("check")
                if retry:
                    break
                time.sleep(0.05)
            assert retry and retry["attempt"] == 2 and retry["task"] == lost["task"]
            evidence(lost, {"status": "success", "output": 0}, 409)
            ident = {k: retry[k] for k in ("run_id", "task", "token")}
            http(base, "/v1/renew", wk, ident)
            evidence(retry, {"status": "success", "output": 42})
            join = claim("join")
            assert join["parents"] == {finished["task"]: 17, lost["task"]: 42}
            evidence(join, {"status": "success", "output": 59})
            detail = http(base, "/v1/runs/" + rid, op)
            assert detail["state"] == "succeeded" and len(detail["events"]) >= 9
            names = [e["kind"] for e in detail["events"]]
            assert "lease_expired" in names and names[-1] == "run_succeeded"
            usage = http(base, "/v1/usage", op)
            assert usage == {"runs": 1, "attempts": 4, "successful_tasks": 3}, usage
            print("restart + fenced redelivery + fan-in", rid, usage)
            poison = workflow(
                "poison",
                [{"id": "a", "activity": "bad", "max_attempts": 2, "retry_seconds": 1}],
            )
            pid = http(base, "/v1/runs", op, poison)["id"]
            evidence(claim("bad"), {"status": "failure", "error": "invalid batch"})
            assert claim("bad") is None
            time.sleep(1.05)
            evidence(claim("bad"), {"status": "failure", "error": "invalid batch"})
            assert http(base, "/v1/runs/" + pid, op)["state"] == "failed"
            cid = http(base, "/v1/runs", op, workflow("cancel", tasks))["id"]
            stale = claim("check")
            for _ in range(2):
                http(base, "/v1/runs/" + cid + "/cancel", op, {})
            evidence(stale, {"status": "success", "output": 1}, 409)
            assert claim("check") is None
            assert http(base, "/v1/runs/" + cid, op)["state"] == "cancelled"
            http(base, "/v1/runs/" + rid + "/cancel", op, {}, 409)
            dead = workflow(
                "abandoned", [{"id": "only", "activity": "orphan", "max_attempts": 1}]
            )
            oid = http(base, "/v1/runs", op, dead)["id"]
            abandoned = claim("orphan")
            for _ in range(100):
                orphan = http(base, "/v1/runs/" + oid, op)
                if orphan["state"] == "failed":
                    break
                time.sleep(0.05)
            assert orphan["state"] == "failed" and orphan["tasks"][0]["attempt"] == 1
            http(
                base,
                "/v1/renew",
                wk,
                {k: abandoned[k] for k in ("run_id", "task", "token")},
                409,
            )
            print("retry budget + cancellation + orphaned final attempt passed")


if __name__ == "__main__":
    smoke()
