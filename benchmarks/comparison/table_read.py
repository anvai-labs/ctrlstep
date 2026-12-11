"""One shared activity implementation for the managed-table comparison."""

import asyncio
import os

import psycopg

# Each SDK's worker has eight slots. Open sessions on first use and reuse them.
sessions = asyncio.LifoQueue(maxsize=8)
for _ in range(8):
    sessions.put_nowait(None)


async def checksum(n):
    conn = await sessions.get()
    try:
        if conn is None:
            conn = await psycopg.AsyncConnection.connect(
                os.environ["BENCH_LAKE_DSN"],
                autocommit=True,
                options="-c default_transaction_read_only=on",
            )
            method = await conn.execute(
                "SELECT a.amname FROM pg_class c JOIN pg_am a ON a.oid=c.relam "
                "WHERE c.oid='ctrlstep_data.batch'::regclass"
            )
            if await method.fetchone() != ("lakehouse",):
                raise RuntimeError(
                    "benchmark requires the managed lakehouse table access method"
                )
        result = await conn.execute("SELECT count(*), sum(id) FROM ctrlstep_data.batch")
        rows, total = await result.fetchone()
        if rows != int(os.environ["BENCH_LAKE_ROWS"]):
            raise ValueError("managed table row count changed")
        return n + int(total)
    finally:
        sessions.put_nowait(conn)
