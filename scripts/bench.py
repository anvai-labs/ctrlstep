#!/usr/bin/env python3
"""Measure a release build on a fresh durable database."""

import os
import secrets
import subprocess
import sys
from smoke import ROOT, database, port, service

os.environ["PROFILE"] = "release"
operator, worker = secrets.token_hex(20), secrets.token_hex(20)
with database() as db, service(db, f"127.0.0.1:{port()}", operator, worker) as url:
    subprocess.run(
        [ROOT / "target/release/examples/benchmark", *sys.argv[1:]],
        env=dict(
            os.environ,
            CTRLSTEP_URL=url,
            CTRLSTEP_OPERATOR_TOKEN=operator,
            CTRLSTEP_WORKER_TOKEN=worker,
        ),
        check=True,
    )
