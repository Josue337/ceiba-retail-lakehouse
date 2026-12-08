"""Serve the real API handler over loopback using the isolated PG17 fixture."""

import json
import subprocess
from contextlib import nullcontext
from decimal import Decimal
from http.server import ThreadingHTTPServer
from io import StringIO

from psycopg.adapt import Transformer

from backend import sales
from backend.local_server import LocalHandler

CONTAINER = "ceiba-dw-perf"
DATABASE = "ceiba_dw_benchmark"
PSQL = (
    "docker",
    "exec",
    "-i",
    CONTAINER,
    "psql",
    "-XqAt",
    "-v",
    "ON_ERROR_STOP=1",
    "-U",
    "ceiba_admin",
    "-d",
    DATABASE,
)


class BenchmarkCursor:
    def execute(self, statement, parameters=()):
        # PostgreSQL literals carry filters for the fixed backend.sales statements.
        parts = statement.strip().split("%s")
        if len(parts) != len(parameters) + 1:
            raise ValueError("Unexpected SQL parameter count")
        query = StringIO(parts[0])
        query.seek(0, 2)
        transformer = Transformer()
        for value, part in zip(parameters, parts[1:], strict=True):
            query.write(transformer.as_literal(value).decode("utf-8"))
            query.write(part)

        completed = subprocess.run(
            PSQL,
            input=(
                "BEGIN READ ONLY; SET LOCAL ROLE ceiba_api;\n"
                f"SELECT row_to_json(result) FROM ({query.getvalue()}) AS result;\n"
                "ROLLBACK;"
            ),
            text=True,
            capture_output=True,
            check=True,
        )
        self.rows = []
        for line in completed.stdout.splitlines():
            # Match psycopg's distinction between JSONB numbers and SQL numeric.
            if statement.lstrip().startswith("SELECT dw."):
                row = json.loads(line)
            else:
                row = json.loads(line, parse_float=Decimal)
                if "dw.customer_analytics(" in statement:
                    row["sales"] = Decimal(row["sales"])
            self.rows.append(tuple(row.values()))

    def fetchone(self):
        return next(iter(self.rows), None)

    def fetchall(self):
        return self.rows


class BenchmarkConnection:
    def cursor(self):
        return nullcontext(BenchmarkCursor())


def main():
    state = subprocess.check_output(
        [
            "docker",
            "inspect",
            "--format",
            "{{.State.Running}} {{.HostConfig.NanoCpus}} {{.HostConfig.Memory}} "
            "{{.HostConfig.NetworkMode}}",
            CONTAINER,
        ],
        text=True,
    ).strip()
    if state != "true 2000000000 2147483648 none":
        raise RuntimeError("Expected isolated benchmark with 2 CPU and 2 GiB")
    sales.connect_database = lambda: nullcontext(BenchmarkConnection())
    with ThreadingHTTPServer(("127.0.0.1", 8015), LocalHandler) as server:
        print("Benchmark API listening on 127.0.0.1:8015", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
