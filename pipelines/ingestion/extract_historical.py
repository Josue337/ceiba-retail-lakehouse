"""Extract historical retail tables from Neon PostgreSQL."""

import csv
import hashlib
import json
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
from dotenv import load_dotenv
from psycopg import IsolationLevel, sql

EXPECTED_COUNTS = {
    "caja": 1309,
    "canal_venta": 4,
    "categoria": 58,
    "cliente": 120011,
    "detalle_factura": 2360406,
    "factura": 648246,
    "horario_tienda": 1246,
    "marca": 400,
    "medio_pago": 7,
    "pago_factura": 673044,
    "precio_producto": 64008,
    "producto": 3465,
    "tienda": 150,
    "zona_comercial": 8,
}


def sha256_file(path: Path) -> str:
    """Calculate SHA-256 without loading the entire file."""
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def count_csv_records(path: Path) -> int:
    """Count CSV records excluding the header."""
    with path.open("r", encoding="utf-8", newline="") as file:
        reader = csv.reader(file)
        next(reader)
        return sum(1 for _ in reader)


def main() -> None:
    """Extract all historical tables in a consistent snapshot."""
    os.umask(0o077)
    load_dotenv(".env")

    dsn = os.environ["NEON_OLTP_DSN"]
    data_dir = Path(os.environ["DATA_DIR"]).resolve()

    started_at = datetime.now(UTC)
    ingestion_date = datetime.now(ZoneInfo("America/Bogota")).date().isoformat()

    run_id = started_at.strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]

    output_dir = data_dir / "staging" / "historical" / run_id
    manifest_dir = data_dir / "staging" / "manifests"

    output_dir.mkdir(parents=True, exist_ok=False)
    manifest_dir.mkdir(parents=True, exist_ok=True)

    manifest = {
        "run_id": run_id,
        "source": "neon",
        "schema": "retail",
        "batch_id": "historical",
        "ingestion_date": ingestion_date,
        "started_at": started_at.isoformat(),
        "status": "RUNNING",
        "tables": [],
    }

    print("Starting historical extraction...")
    print("Run ID:", run_id)

    try:
        with psycopg.connect(dsn, connect_timeout=30) as conn:
            conn.read_only = True
            conn.isolation_level = IsolationLevel.REPEATABLE_READ

            with conn.cursor() as cur:
                cur.execute("SET TIME ZONE 'America/Bogota'")
                cur.execute("SET DateStyle TO 'ISO, YMD'")
                cur.execute("SET client_encoding TO 'UTF8'")

                cur.execute("SHOW transaction_read_only")
                assert cur.fetchone()[0] == "on"

                cur.execute("SHOW transaction_isolation")
                assert cur.fetchone()[0] == "repeatable read"

                for table, expected in EXPECTED_COUNTS.items():
                    print(f"Extracting {table}...", flush=True)

                    identifier = sql.Identifier("retail", table)

                    cur.execute(sql.SQL("SELECT COUNT(*) FROM {}").format(identifier))
                    source_count = cur.fetchone()[0]

                    if source_count != expected:
                        raise RuntimeError(f"Unexpected source count: {table}")

                    output_file = output_dir / f"{table}.csv"
                    temp_file = output_dir / f"{table}.csv.part"

                    copy_query = sql.SQL(
                        "COPY {} TO STDOUT WITH "
                        "(FORMAT CSV, HEADER TRUE, ENCODING 'UTF8', NULL '\\N')"
                    ).format(identifier)

                    with temp_file.open("wb") as file:
                        with cur.copy(copy_query) as copy:
                            for block in copy:
                                file.write(block)

                    exported_count = count_csv_records(temp_file)

                    if exported_count != source_count:
                        raise RuntimeError(f"CSV count mismatch: {table}")

                    temp_file.rename(output_file)

                    manifest["tables"].append(
                        {
                            "table": table,
                            "file": str(output_file.relative_to(data_dir)),
                            "expected_records": expected,
                            "source_records": source_count,
                            "exported_records": exported_count,
                            "size_bytes": output_file.stat().st_size,
                            "sha256": sha256_file(output_file),
                        }
                    )

                    print(
                        f"  OK: {exported_count:,} records",
                        flush=True,
                    )

        manifest["status"] = "COMPLETED"

    except Exception as exc:
        manifest["status"] = "FAILED"
        manifest["error_type"] = type(exc).__name__
        raise SystemExit(f"Extraction failed: {type(exc).__name__}") from None

    finally:
        manifest["completed_at"] = datetime.now(UTC).isoformat()

        manifest["total_records"] = sum(
            table["exported_records"] for table in manifest["tables"]
        )

        manifest["total_tables"] = len(manifest["tables"])

        manifest_path = manifest_dir / f"historical_{run_id}.json"

        manifest_path.write_text(
            json.dumps(manifest, indent=2),
            encoding="utf-8",
        )

        print("Manifest:", manifest_path)

    print("Total tables:", manifest["total_tables"])
    print("Total records:", manifest["total_records"])
    print("SUCCESS: Historical extraction completed.")


if __name__ == "__main__":
    main()
