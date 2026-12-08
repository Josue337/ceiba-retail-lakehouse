"""Compare preserved endpoints on an isolated, Unix-socket-only benchmark."""

import argparse
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from time import perf_counter

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parent
ENDPOINTS = ("product", "payment")


def measure(connection_options, schema, endpoint, run, barrier=None):
    with psycopg.connect(**connection_options) as connection:
        connection.execute("SET ROLE ceiba_api")
        statement = sql.SQL(
            "EXPLAIN (ANALYZE, BUFFERS, SETTINGS, TIMING OFF, FORMAT JSON) "
            "SELECT pg_column_size({}(NULL, NULL, NULL, NULL))"
        ).format(sql.Identifier(schema, f"{endpoint}_analytics"))
        if barrier is not None:
            barrier.wait(timeout=15)
        started = perf_counter()
        plan = connection.execute(statement).fetchone()[0][0]
        return {
            "run": run,
            "mode": "concurrent" if barrier is not None else "individual",
            "schema": schema,
            "endpoint": endpoint,
            "execution_ms": plan["Execution Time"],
            "wall_ms": round((perf_counter() - started) * 1000, 1),
            "temp_read": plan["Plan"].get("Temp Read Blocks", 0),
            "temp_written": plan["Plan"].get("Temp Written Blocks", 0),
        }


def report(connection_options, runs, schemas):
    for run in range(1, runs + 1):
        for schema in schemas if run % 2 else schemas[::-1]:
            for endpoint in ENDPOINTS:
                print(
                    json.dumps(measure(connection_options, schema, endpoint, run)),
                    flush=True,
                )
            barrier = Barrier(len(ENDPOINTS))
            with ThreadPoolExecutor(len(ENDPOINTS)) as pool:
                pending = [
                    pool.submit(
                        measure, connection_options, schema, endpoint, run, barrier
                    )
                    for endpoint in ENDPOINTS
                ]
                for result in pending:
                    print(json.dumps(result.result()), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("socket", type=Path)
    parser.add_argument("--port", type=int, default=5432)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--regression", action="store_true")
    parser.add_argument("--work-mem")
    parser.add_argument("--jit", choices=("on", "off"))
    parser.add_argument("--schema", action="append")
    args = parser.parse_args()
    socket = args.socket.resolve()
    if not socket.is_dir() or any(char in str(socket) for char in ",\n"):
        parser.error("Use a single local Unix socket directory")
    if args.runs < 1:
        parser.error("--runs must be positive")

    # Keep libpq service and host-address defaults from overriding the socket.
    os.environ.pop("PGSERVICE", None)
    os.environ.pop("PGHOSTADDR", None)
    options = {
        "host": str(socket),
        "port": args.port,
        "user": "ceiba_admin",
        "dbname": "ceiba_dw_benchmark",
        "autocommit": True,
        "connect_timeout": 5,
    }
    settings = []
    if args.work_mem is not None:
        if not args.work_mem.isascii() or not (
            args.work_mem.endswith("MB") and args.work_mem[:-2].isdigit()
        ):
            parser.error("--work-mem must be an integer followed by MB")
        settings.append(f"-c work_mem={args.work_mem}")
    if args.jit is not None:
        settings.append(f"-c jit={args.jit}")
    options["options"] = " ".join(settings)
    schemas = args.schema or ["benchmark_reference", "dw"]
    with psycopg.connect(**options) as connection:
        connection.add_notice_handler(
            lambda notice: print(notice.message_primary, flush=True)
        )
        if args.regression:
            connection.execute((ROOT / "regression.sql").read_text())
            print("Regression passed", flush=True)
            return
        meta = connection.execute(
            "SELECT version(), current_setting('work_mem'), current_setting('jit'), "
            "current_setting('max_parallel_workers_per_gather')"
        ).fetchone()
        print(
            json.dumps(
                {
                    "version": meta[0],
                    "work_mem": meta[1],
                    "jit": meta[2],
                    "workers_per_gather": meta[3],
                }
            ),
            flush=True,
        )
        counts = connection.execute(
            "SELECT (SELECT count(*) FROM dw.fact_factura), "
            "(SELECT count(*) FROM dw.fact_ventas), "
            "(SELECT count(*) FROM dw.fact_pagos)"
        ).fetchone()
        if counts != (730_000, 2_665_000, 760_000):
            parser.error(f"Unexpected synthetic fixture counts: {counts}")
    report(options, args.runs, schemas)


if __name__ == "__main__":
    main()
