"""Start a disposable local Azure Blob, Queue and Table emulator for the SDK smoke."""

import base64
import contextlib
import json
import os
import secrets
import socket
import subprocess
import time


@contextlib.contextmanager
def emulator():
    key = base64.b64encode(secrets.token_bytes(32)).decode()
    env = dict(os.environ, AZURITE_ACCOUNTS="ctrlstep:" + key)
    services = {"Blob": 10000, "Queue": 10001, "Table": 10002}
    publish = [
        item for port in services.values() for item in ("-p", f"127.0.0.1::{port}")
    ]
    image = os.environ.get(
        "AZURITE_IMAGE", "mcr.microsoft.com/azure-storage/azurite:latest"
    )
    cid = subprocess.check_output(
        [
            "docker",
            "run",
            "--rm",
            "-d",
            *publish,
            "-e",
            "AZURITE_ACCOUNTS",
            image,
            "azurite",
            "--blobHost",
            "0.0.0.0",
            "--queueHost",
            "0.0.0.0",
            "--tableHost",
            "0.0.0.0",
            "--skipApiVersionCheck",
        ],
        env=env,
        text=True,
    ).strip()
    try:
        ports = json.loads(
            subprocess.check_output(
                [
                    "docker",
                    "inspect",
                    "--format",
                    "{{json .NetworkSettings.Ports}}",
                    cid,
                ]
            )
        )
        endpoints = []
        for name, port in services.items():
            local = int(ports[f"{port}/tcp"][0]["HostPort"])
            for _ in range(100):
                try:
                    with socket.create_connection(("127.0.0.1", local), timeout=0.2):
                        break
                except OSError:
                    time.sleep(0.05)
            else:
                raise RuntimeError("Azurite did not start")
            endpoints.append(f"{name}Endpoint=http://127.0.0.1:{local}/ctrlstep")
        yield ";".join(
            [
                "DefaultEndpointsProtocol=http",
                "AccountName=ctrlstep",
                "AccountKey=" + key,
                *endpoints,
            ]
        )
    finally:
        subprocess.run(
            ["docker", "stop", "-t", "2", cid], check=True, stdout=subprocess.DEVNULL
        )
