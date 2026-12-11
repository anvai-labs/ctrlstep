"""Fresh Docker network, PostgreSQL data volume and coordinator per trial (Linux)."""

import ipaddress
import json
import secrets
import subprocess
import time
import uuid
from contextlib import ExitStack, contextmanager
from pathlib import Path

import psycopg

HERE = Path(__file__).resolve().parent
PG = "postgres@sha256:933463a6c8eba2b9f5cd414138738cd8d5519cd2c471214c222652f547a66a32"
HATCHET = "ghcr.io/hatchet-dev/hatchet/hatchet-lite@sha256:de05db2be0287955b6c335fbdffe1af294caabc87d0a2ac343c0ef19bbce3f3a"
TEMPORAL = "temporalio/server@sha256:58396de462cc6bba5fc9590412ca1a1e7a112f2a1ae048b1db93b0ca5d8aa3a3"
ADMIN = "temporalio/admin-tools@sha256:3543f8b37ea077e2a220e56644ddb87024ad1b4311d217de57faed0b49ef40d5"


def docker(*args):
    return subprocess.check_output(
        ["docker", *map(str, args)], text=True, stderr=subprocess.PIPE
    ).strip()


def create_network(name):
    routes = json.loads(
        subprocess.check_output(
            ["ip", "-j", "-4", "route", "show", "table", "all"], text=True
        )
    )
    occupied = [
        ipaddress.ip_network(r["dst"], strict=False)
        for r in routes
        if r.get("dst") and r["dst"] not in {"default", "0.0.0.0/0"}
    ]
    # The pool is deliberately disjoint from the reserved 192.168.1.0/24 LAN.
    # Shuffle to avoid competing for the same range in concurrent invocations.
    candidates = list(ipaddress.ip_network("10.203.0.0/16").subnets(new_prefix=28))
    secrets.SystemRandom().shuffle(candidates)
    for subnet in candidates:
        if any(subnet.overlaps(route) for route in occupied):
            continue
        try:
            docker("network", "create", "--subnet", str(subnet), name)
            return
        except subprocess.CalledProcessError as error:
            if "overlap" not in error.stderr.lower():
                raise
    raise RuntimeError("no available benchmark subnet in 10.203.0.0/16")


def until(fn, timeout=75):
    deadline = time.monotonic() + timeout
    while True:
        try:
            return fn()
        except (subprocess.CalledProcessError, OSError, psycopg.OperationalError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.35)


def port(container, internal):
    return docker("port", container, f"{internal}/tcp").rsplit(":", 1)[1]


def group(container):
    pid = docker("inspect", "--format", "{{.State.Pid}}", container)
    cgroup = Path(f"/proc/{pid}/cgroup").read_text().strip().split("::", 1)[1]
    return Path("/sys/fs/cgroup") / cgroup.lstrip("/")


@contextmanager
def provision(engine):
    network = "ctrlstep-bench-" + uuid.uuid4().hex[:12]
    password = secrets.token_hex(20)
    settings = {}
    with ExitStack() as clean:
        create_network(network)
        clean.callback(docker, "network", "rm", network)

        def start(role, image, *, env=None, ports=(), extra=(), args=()):
            name = network + "-" + role
            flags = [
                part for k, v in (env or {}).items() for part in ("-e", f"{k}={v}")
            ]
            bindings = [part for p in ports for part in ("-p", f"127.0.0.1::{p}")]
            docker(
                "run",
                "-d",
                "--name",
                name,
                "--network",
                network,
                "--network-alias",
                role,
                *bindings,
                *flags,
                *extra,
                image,
                *args,
            )
            clean.callback(docker, "rm", "-fv", name)
            return name

        db = start(
            "db",
            PG,
            env={"POSTGRES_PASSWORD": password, "POSTGRES_DB": "bench"},
            ports=[5432],
            args=["postgres", "-c", "max_connections=200"],
        )
        dsn = f"postgresql://postgres:{password}@127.0.0.1:{port(db,5432)}/bench"
        connection = until(
            lambda: psycopg.connect(dsn, autocommit=True, connect_timeout=2)
        )
        clean.callback(connection.close)
        internal = f"postgresql://postgres:{password}@db:5432/bench?sslmode=disable"
        if engine == "ctrlstep":
            binary = HERE.parents[1] / "target/release/ctrlstep-server"
            if not binary.is_file():
                raise FileNotFoundError("build target/release/ctrlstep-server first")
            settings = {
                "BENCH_OPERATOR": secrets.token_hex(24),
                "BENCH_WORKER": secrets.token_hex(24),
            }
            service = start(
                "engine",
                PG,
                ports=[7842],
                extra=["--entrypoint", "/ctrlstep", "-v", f"{binary}:/ctrlstep:ro"],
                env={
                    "DATABASE_URL": internal,
                    "CTRLSTEP_LISTEN": "0.0.0.0:7842",
                    "CTRLSTEP_OPERATOR_TOKEN": settings["BENCH_OPERATOR"],
                    "CTRLSTEP_WORKER_TOKEN": settings["BENCH_WORKER"],
                },
            )
            settings["BENCH_URL"] = "http://127.0.0.1:" + port(service, 7842)
        elif engine == "hatchet":
            service = start(
                "engine",
                HATCHET,
                ports=[7077, 8888],
                env={
                    "DATABASE_URL": internal,
                    "SERVER_GRPC_BIND_ADDRESS": "0.0.0.0",
                    "SERVER_GRPC_INSECURE": "t",
                    "SERVER_GRPC_PORT": "7077",
                    "SERVER_GRPC_BROADCAST_ADDRESS": "localhost:7077",
                    "SERVER_INTERNAL_CLIENT_INTERNAL_GRPC_BROADCAST_ADDRESS": "localhost:7077",
                    "SERVER_URL": "http://localhost:8888",
                    "SERVER_AUTH_COOKIE_DOMAIN": "localhost",
                    "SERVER_AUTH_COOKIE_INSECURE": "t",
                },
            )
            token = until(
                lambda: docker(
                    "exec",
                    service,
                    "./hatchet-admin",
                    "token",
                    "create",
                    "--config",
                    "./config",
                    "--name",
                    "benchmark",
                )
            )
            settings = {
                "HATCHET_CLIENT_TOKEN": token,
                "HATCHET_CLIENT_HOST_PORT": "127.0.0.1:" + port(service, 7077),
                "HATCHET_CLIENT_SERVER_URL": "http://127.0.0.1:" + port(service, 8888),
                "HATCHET_CLIENT_TLS_STRATEGY": "none",
                "HATCHET_CLIENT_TLS_CONFIG__STRATEGY": "none",
            }
        elif engine == "temporal":
            sql = """
set -eu
for db in temporal temporal_visibility; do
  kind=temporal
  if [ "$db" = temporal_visibility ]; then kind=visibility; fi
  tool() { temporal-sql-tool --plugin postgres12 --ep db -u postgres -p 5432 --db "$db" "$@"; }
  tool create
  tool setup-schema -v 0.0
  tool update-schema -d "/etc/temporal/schema/postgresql/v12/$kind/versioned"
done
"""
            docker(
                "run",
                "--rm",
                "--network",
                network,
                "-e",
                "SQL_PASSWORD=" + password,
                "--entrypoint",
                "sh",
                ADMIN,
                "-c",
                sql,
            )
            service = start(
                "engine",
                TEMPORAL,
                ports=[7233],
                extra=[
                    "-v",
                    f"{HERE / 'temporal-dynamic.yaml'}:/etc/temporal/config/dynamicconfig/docker.yaml:ro",
                ],
                env={
                    "NUM_HISTORY_SHARDS": "4",
                    "DB": "postgres12",
                    "DB_PORT": "5432",
                    "POSTGRES_USER": "postgres",
                    "POSTGRES_PWD": password,
                    "POSTGRES_SEEDS": "db",
                    "BIND_ON_IP": "0.0.0.0",
                },
            )
            until(
                lambda: docker(
                    "run",
                    "--rm",
                    "--network",
                    network,
                    "--entrypoint",
                    "temporal",
                    ADMIN,
                    "operator",
                    "namespace",
                    "create",
                    "--namespace",
                    "bench",
                    "--address",
                    "engine:7233",
                )
            )
            settings = {"BENCH_ADDRESS": "127.0.0.1:" + port(service, 7233)}
        else:
            raise ValueError(engine)
        yield settings, connection, (group(db), group(service))
