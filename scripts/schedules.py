"""Executable interval scheduling contract, including a scheduler outage."""

import os
import secrets
import subprocess
import time
import uuid
from pathlib import Path

from smoke import database, http, port, service, workflow


def replica_startup(dsn, op, wk):
    pg_bin = os.getenv("PG_BIN") or subprocess.check_output(
        ["pg_config", "--bindir"], text=True
    ).strip()
    # Hold the table locks of a tick up to its event write. A new replica
    # should repair the missing event index without blocking on the others.
    with subprocess.Popen(
        [Path(pg_bin) / "psql", "-XqAt", "-v", "ON_ERROR_STOP=1", dsn],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as writer:
        writer.stdin.write(
            "DROP INDEX cs_history; BEGIN; "
            "LOCK TABLE cs_schedules, cs_runs, cs_tasks IN ROW EXCLUSIVE MODE; "
            "SELECT 'locked';\n"
        )
        writer.stdin.flush()
        assert writer.stdout.readline().strip() == "locked"
        with service(dsn, f"127.0.0.1:{port()}", op, wk):
            writer.stdin.write("SELECT 'cs_history'::regclass; ROLLBACK;\n")
            writer.stdin.flush()
            assert writer.stdout.readline().strip() == "cs_history"


def smoke():
    op, wk = secrets.token_hex(20), secrets.token_hex(20)
    listen = f"127.0.0.1:{port()}"
    with database() as dsn:
        with service(dsn, listen, op, wk) as url:
            replica_startup(dsn, op, wk)
            spec = {
                "every_seconds": 2,
                "workflow": workflow("twice", [{"id": "s", "activity": "receipt"}]),
            }
            schedule = http(url, "/v1/schedules", op, spec)["id"]
            assert uuid.UUID(schedule).version == 7
            assert http(url, "/v1/schedules", op, spec)["id"] == schedule
            http(url, "/v1/schedules", op, {**spec, "every_seconds": 9}, 409)
            http(url, "/v1/schedules", wk, status=401)
        time.sleep(4.15)
        with service(dsn, listen, op, wk) as url, service(
            dsn, f"127.0.0.1:{port()}", op, wk
        ):
            path = "/v1/schedules/" + schedule
            for _ in range(80):
                if http(url, "/v1/runs", op)["runs"]:
                    break
                time.sleep(0.025)
            for _ in range(2):
                http(url, path + "/pause", op, {})
            assert http(url, "/v1/schedules", op)["schedules"][0]["paused"]
            time.sleep(2.1)
            runs = http(url, "/v1/runs", op)["runs"]
            assert len(runs) == 1 and runs[0]["key"].startswith("cs-slot-"), runs
            http(url, path + "/resume", op, {})
            for _ in range(120):
                if len(http(url, "/v1/runs", op)["runs"]) == 2:
                    break
                time.sleep(0.04)
            assert len(http(url, "/v1/runs", op)["runs"]) == 2
            print(
                "interval schedule survived restart; concurrent schedulers coalesced missed slots; pause/resume passed"
            )


if __name__ == "__main__":
    smoke()
