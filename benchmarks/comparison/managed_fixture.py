"""Publish an immutable batch through pgdatalake and run the comparison against it."""

import argparse
import json
import os
import subprocess
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
from smoke import database


def trino(statement):
    return subprocess.check_output(
        [
            "docker",
            "exec",
            os.getenv("TRINO_CONTAINER", "pgdatalake-trino-1"),
            "trino",
            "--output-format",
            "TSV",
            "--execute",
            statement,
        ],
        text=True,
        timeout=90,
    ).strip()


@contextmanager
def table(pg):
    rows = 100_000
    total = rows * (rows + 1) // 2
    identities = json.loads(
        (pg / "src/test/lakehouse/fixtures/seaweedfs-s3.config.json").read_text()
    )["identities"]
    schema = "cs_bench_" + uuid.uuid4().hex
    name = f"iceberg.{schema}.batch"
    with database() as dsn:
        trino(f"CREATE SCHEMA iceberg.{schema}")
        try:
            trino(f"CREATE TABLE {name} (id bigint) WITH (format_version=2)")
            with psycopg.connect(dsn, autocommit=True) as db:
                db.execute("CREATE EXTENSION lakehouse")
                db.execute("CREATE SCHEMA ctrlstep_data")
                db.execute("CREATE ROLE bench_reader LOGIN")
                db.execute(
                    """CREATE SERVER bench_lake FOREIGN DATA WRAPPER lakehouse_fdw OPTIONS
                    (endpoint 'http://127.0.0.1:8181/catalog',warehouse 'smoke',s3_endpoint 'http://127.0.0.1:9000')"""
                )
                for role, identity in (
                    ("postgres", "lakehouse-test"),
                    ("bench_reader", "lakehouse-reader"),
                ):
                    key = next(
                        i["credentials"][0] for i in identities if i["name"] == identity
                    )
                    db.execute(
                        sql.SQL(
                            "CREATE USER MAPPING FOR {} SERVER bench_lake OPTIONS (s3_access_key {},s3_secret_key {})"
                        ).format(
                            sql.Identifier(role),
                            sql.Literal(key["accessKey"]),
                            sql.Literal(key["secretKey"]),
                        )
                    )
                db.execute(
                    "CREATE TABLE ctrlstep_data.batch (id bigint) USING lakehouse WITH (write_mode='staged')"
                )
                db.execute(
                    "SELECT lakehouse.attach_table('ctrlstep_data.batch'::regclass,%s,'bench_lake')",
                    (schema + ".batch",),
                )
                db.execute(
                    "INSERT INTO ctrlstep_data.batch SELECT generate_series(1,%s)::bigint",
                    (rows,),
                )
                published = db.execute(
                    "SELECT lakehouse.publish_staged('ctrlstep_data.batch')"
                ).fetchone()[0]
                if published < 1:
                    raise RuntimeError("no staged files published")
                db.execute(
                    "GRANT USAGE ON SCHEMA ctrlstep_data,lakehouse TO bench_reader"
                )
                db.execute("GRANT USAGE ON FOREIGN SERVER bench_lake TO bench_reader")
                db.execute("GRANT SELECT ON ctrlstep_data.batch TO bench_reader")

            def snapshot():
                return trino(
                    f"""SELECT snapshot_id FROM iceberg.{schema}."batch$refs" WHERE name='main'"""
                )

            pin = snapshot()
            if not pin.isdigit() or trino(
                f"SELECT count(*),sum(id) FROM {name}"
            ).split() != [str(rows), str(total)]:
                raise ValueError("Trino verification failed")
            print(
                f"Trino verified {rows:,} rows, sum {total:,}, snapshot {pin}",
                flush=True,
            )
            yield {
                "BENCH_LAKE_DSN": make_conninfo(dsn, user="bench_reader"),
                "BENCH_LAKE_ROWS": str(rows),
                "BENCH_LAKE_SUM": str(total),
                "BENCH_LAKE_SNAPSHOT": pin,
            }
            if snapshot() != pin:
                raise RuntimeError("dataset changed during the comparison")
        finally:
            trino(f"DROP TABLE IF EXISTS {name}")
            trino(f"DROP SCHEMA IF EXISTS iceberg.{schema}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pgdatalake", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=100)
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()
    os.environ.setdefault(
        "PG_BIN",
        str(
            args.pgdatalake / "build/managed-fdw-parity/tmp_install/usr/local/pgsql/bin"
        ),
    )
    with table(args.pgdatalake) as settings:
        subprocess.run(
            [
                sys.executable,
                HERE / "suite.py",
                "--managed",
                "--runs",
                str(args.runs),
                "--trials",
                str(args.trials),
                "--out",
                args.out,
            ],
            env={**os.environ, **settings},
            check=True,
        )
