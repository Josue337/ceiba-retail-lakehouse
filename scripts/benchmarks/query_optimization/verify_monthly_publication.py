"""Validate synthetic Gold generation changes in separate PostgreSQL sessions."""

import json
import subprocess
from pathlib import Path
from queue import Queue
from threading import Thread
from time import perf_counter

FIXTURE = Path(__file__).with_name("monthly_change_fixture.sql")
PSQL = (
    "docker",
    "exec",
    "-i",
    "ceiba-dw-perf",
    "psql",
    "-XqAt",
    "-v",
    "ON_ERROR_STOP=1",
    "-U",
    "ceiba_admin",
    "-d",
    "ceiba_dw_benchmark",
)
SNAPSHOT = """
SELECT jsonb_build_object(
    'pointer', g.generation,
    'aggregate', a.generation,
    'fast', dw_product_monthly.can_serve('2026-09-01', '2026-10-31', NULL, NULL),
    'result', dw.product_analytics('2026-09-01', '2026-10-31', NULL, NULL)->'summary'
)
FROM dw.etl_gold_current g CROSS JOIN dw_product_monthly.current a
WHERE g.singleton AND a.singleton;
"""
REFRESH = """
SET LOCAL ROLE ceiba_etl;
SELECT dw_product_monthly.refresh_generation(2, repeat('6', 64));
RESET ROLE;
"""
RECONCILE = """
DO $$
DECLARE
    result jsonb;
BEGIN
    result := dw.product_analytics('2026-09-01', '2026-10-31', NULL, NULL);
    IF NOT result @> '{
        "summary": {"sales": 15.98, "invoiceCount": 3, "productCount": 2},
        "products": [{"sku": "SKU00001", "invoiceCount": 3},
                     {"sku": "SKU00002", "invoiceCount": 1}]
    }' OR result IS DISTINCT FROM benchmark_reference.product_analytics(
        '2026-09-01', '2026-10-31', NULL, NULL)
      OR result IS DISTINCT FROM dw_product_monthly.product_analytics_015(
        '2026-09-01', '2026-10-31', NULL, NULL)
      OR dw.product_analytics('2025-01-01', '2025-01-31', NULL, NULL) IS DISTINCT FROM
         dw_product_monthly.product_analytics_015(
             '2025-01-01', '2025-01-31', NULL, NULL) THEN
        RAISE EXCEPTION 'Generation 2 reconciliation failed';
    END IF;
END
$$;
"""


class Session:
    def __enter__(self):
        self.process = subprocess.Popen(
            PSQL,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        self.lines = Queue()
        Thread(target=self.read_output, daemon=True).start()
        self.run("""
            DO $$ BEGIN
                IF current_database() <> 'ceiba_dw_benchmark' THEN
                    RAISE EXCEPTION 'Synthetic benchmark required';
                END IF;
            END $$;
        """)
        return self

    def read_output(self):
        for line in self.process.stdout:
            self.lines.put(line.rstrip("\n"))
        self.lines.put(None)

    def run(self, source):
        marker = "CEIBA_MONTHLY_SQL_END"
        self.process.stdin.write(f"{source}\n\\echo {marker}\n")
        self.process.stdin.flush()
        output = []
        while True:
            line = self.lines.get(timeout=180)
            if line is None:
                raise RuntimeError("\n".join(output))
            if line == marker:
                return output
            if line:
                output.append(line)

    def __exit__(self, kind, value, traceback):
        self.process.stdin.close()
        self.process.wait(timeout=15)


def inspect(session):
    return json.loads(session.run(SNAPSHOT)[0])


def refresh(session):
    started = perf_counter()
    result = json.loads(session.run(REFRESH)[0])
    result["client_ms"] = round(1000 * (perf_counter() - started), 2)
    return result


def main():
    with Session() as writer, Session() as reader, Session() as repeatable:
        original = inspect(reader)
        assert original["pointer"] == original["aggregate"] == 1
        assert original["fast"] and original["result"]["invoiceCount"] == 0
        fixture = FIXTURE.read_text(encoding="utf-8")

        writer.run("BEGIN;" + fixture)
        pending = inspect(writer)
        assert pending["pointer"] == 2 and pending["aggregate"] == 1
        assert not pending["fast"] and pending["result"]["invoiceCount"] == 3
        writer.run("""
            DO $$ BEGIN
                BEGIN
                    PERFORM dw_product_monthly.refresh_generation(1, repeat('6', 64));
                    RAISE EXCEPTION 'Obsolete generation accepted';
                EXCEPTION WHEN no_data_found THEN NULL;
                END;
            END $$;
            SAVEPOINT before_refresh;
        """)
        first = refresh(writer)
        assert first["status"] == "incremental" and first["months_rebuilt"] == 3
        writer.run("ROLLBACK TO SAVEPOINT before_refresh;")
        assert inspect(writer) == pending
        writer.run("ROLLBACK;")
        assert inspect(reader) == original

        writer.run("BEGIN;" + fixture)
        changed = refresh(writer)
        assert changed["status"] == "incremental" and changed["months_rebuilt"] == 3
        retry = refresh(writer)
        assert retry["status"] == "already_current" and retry["months_rebuilt"] == 0
        writer.run(RECONCILE)
        expected = inspect(writer)
        assert expected["aggregate"] == expected["pointer"] == 2
        assert expected["fast"] and expected["result"]["sales"] == 15.98

        repeatable.run("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;")
        assert inspect(repeatable) == inspect(reader) == original
        writer.run("COMMIT;")
        assert inspect(repeatable) == original
        assert inspect(reader) == expected
        repeatable.run("ROLLBACK;")
        assert inspect(repeatable) == expected

        print(
            json.dumps(
                {
                    "rollback_refresh": first,
                    "published_refresh": changed,
                    "idempotent_retry": retry,
                    "reader_generation_before": original["pointer"],
                    "reader_generation_after": expected["pointer"],
                    "repeatable_read_preserved": True,
                    "generation_2_summary": expected["result"],
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
