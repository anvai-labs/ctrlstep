"""A fresh official AWS Emulator process with its own credentials and certificate."""

import configparser
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from urllib.parse import urlsplit

import boto3
from botocore.config import Config


@contextmanager
def local_aws():
    binary = os.getenv("CTRLSTEP_AWS_EMULATOR") or shutil.which("aws-emulator")
    if not binary:
        raise RuntimeError(
            "install AWS Emulator or set CTRLSTEP_AWS_EMULATOR to its binary"
        )
    env = {k: v for k, v in os.environ.items() if not k.startswith("AWS_")}
    with tempfile.TemporaryFile(mode="w+") as log:
        proc = subprocess.Popen(
            [
                binary,
                "--port",
                "0",
                "--bind",
                "127.0.0.1",
                "--telemetry",
                "off",
                "--auth",
                "on",
                "--idle-timeout",
                "120",
            ],
            env=env,
            stdout=log,
            stderr=log,
        )
        try:
            # Use pread so reading startup logs cannot move the subprocess's write offset.
            deadline = time.monotonic() + 25
            ready = None
            while time.monotonic() < deadline and proc.poll() is None and not ready:
                for line in os.pread(log.fileno(), 256 * 1024, 0).splitlines():
                    try:
                        record = json.loads(line)
                    except ValueError:
                        continue
                    fields = record.get("fields", record)
                    if fields.get("message") == "emulator server information":
                        ready = fields
                        break
                if not ready:
                    time.sleep(0.05)
            if not ready:
                raise RuntimeError("AWS Emulator did not become ready")
            endpoint = ready["endpoint_url"]
            route = urlsplit(endpoint)
            if route.scheme != "https" or route.hostname != "127.0.0.1":
                raise ValueError("AWS Emulator must use its TLS loopback endpoint")
            credentials = configparser.ConfigParser()
            credentials.read(
                Path(ready["config_file"]).with_name("emulator_credentials")
            )
            profile = credentials["default"]
            session = boto3.Session(
                aws_access_key_id=profile["aws_access_key_id"],
                aws_secret_access_key=profile["aws_secret_access_key"],
                region_name="us-east-1",
            )

            def client(service):
                return session.client(
                    service,
                    endpoint_url=endpoint,
                    verify=ready["ca_file"],
                    config=Config(
                        retries={"total_max_attempts": 1},
                        connect_timeout=2,
                        read_timeout=8,
                        s3={"addressing_style": "path"},
                        proxies={},
                    ),
                )

            yield client
        finally:
            proc.terminate()
            proc.wait(timeout=15)
