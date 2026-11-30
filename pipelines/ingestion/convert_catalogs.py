"""Convert Excel reference catalogs into Landing CSV files."""

import csv
import hashlib
import json
import os
import re
import unicodedata
import uuid
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from openpyxl import load_workbook

CATALOGS = {
    "divipola_geografia": {
        "sheet": "DIVIPOLA",
        "header_row": 4,
        "expected_columns": 7,
        "expected_records": 62,
    },
    "festivos_colombia": {
        "sheet": "Festivos",
        "header_row": 1,
        "expected_columns": 3,
        "expected_records": 72,
    },
    "metas_venta": {
        "sheet": "Metas 2025-2026",
        "header_row": 3,
        "expected_columns": 26,
        "expected_records": 151,
    },
}

NULL_VALUE = r"\N"


def sha256_file(path: Path) -> str:
    """Calculate file integrity hash."""
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def normalize_header(value: str) -> str:
    """Create compatible column names for Glue and Athena."""
    text = unicodedata.normalize("NFKD", str(value))
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-zA-Z0-9]+", "_", text.lower())
    return text.strip("_")


def convert_value(value):
    """Preserve values using CSV-compatible representations."""
    if value is None:
        return NULL_VALUE

    if isinstance(value, datetime):
        return value.date().isoformat()

    if isinstance(value, date):
        return value.isoformat()

    if value == NULL_VALUE:
        raise ValueError("Literal NULL marker collision")

    return value


def geographic_code(value, width: int) -> str:
    """Restore leading zeros in geographic identifiers."""
    text = str(value)

    if not text.isdigit() or len(text) > width:
        raise ValueError("Invalid geographic code")

    return text.zfill(width)


def convert_catalog(
    name: str,
    config: dict,
    source_dir: Path,
    output_dir: Path,
    data_dir: Path,
) -> dict:
    """Convert one catalog and validate its record count."""
    source = source_dir / f"{name}.xlsx"
    destination = output_dir / f"{name}.csv"
    temporary = output_dir / f"{name}.csv.part"

    workbook = load_workbook(
        source,
        read_only=True,
        data_only=True,
    )

    try:
        sheet = workbook[config["sheet"]]

        rows = sheet.iter_rows(
            min_row=config["header_row"],
            values_only=True,
        )

        original_headers = list(next(rows))

        if len(original_headers) != config["expected_columns"]:
            raise ValueError(f"Unexpected columns: {name}")

        if any(header is None for header in original_headers):
            raise ValueError(f"Missing header: {name}")

        headers = [normalize_header(header) for header in original_headers]

        if not all(headers) or len(set(headers)) != len(headers):
            raise ValueError(f"Invalid headers: {name}")

        count = 0

        with temporary.open("w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(headers)

            for row in rows:
                if all(value is None for value in row):
                    continue

                values = [convert_value(value) for value in row]

                if name == "divipola_geografia":
                    values[0] = geographic_code(row[0], 2)
                    values[2] = geographic_code(row[2], 5)

                writer.writerow(values)
                count += 1

        if count != config["expected_records"]:
            raise ValueError(
                f"{name}: expected {config['expected_records']}, found {count}"
            )

        with temporary.open(encoding="utf-8", newline="") as file:
            reader = csv.reader(file)
            assert next(reader) == headers

            verified_count = 0

            for row in reader:
                if len(row) != len(headers):
                    raise ValueError(f"Invalid CSV row: {name}")

                verified_count += 1

        if verified_count != count:
            raise ValueError(f"CSV count mismatch: {name}")

        temporary.rename(destination)

        return {
            "table": name,
            "source_file": source.name,
            "source_sha256": sha256_file(source),
            "sheet": config["sheet"],
            "header_row": config["header_row"],
            "original_headers": original_headers,
            "csv_headers": headers,
            "file": str(destination.relative_to(data_dir)),
            "expected_records": config["expected_records"],
            "source_records": count,
            "exported_records": verified_count,
            "size_bytes": destination.stat().st_size,
            "sha256": sha256_file(destination),
        }

    finally:
        workbook.close()


def main() -> None:
    """Convert all reference catalogs."""
    os.umask(0o077)
    load_dotenv(".env")

    data_dir = Path(os.environ["DATA_DIR"]).resolve()
    source_dir = data_dir / "catalogos"

    started_at = datetime.now(UTC)

    run_id = started_at.strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]

    output_dir = data_dir / "staging" / "catalogs" / run_id
    manifest_dir = data_dir / "staging" / "manifests"

    output_dir.mkdir(parents=True, exist_ok=False)
    manifest_dir.mkdir(parents=True, exist_ok=True)

    manifest = {
        "run_id": run_id,
        "source": "archivo",
        "batch_id": "catalogs",
        "ingestion_date": datetime.now(ZoneInfo("America/Bogota")).date().isoformat(),
        "started_at": started_at.isoformat(),
        "status": "RUNNING",
        "null_value": NULL_VALUE,
        "tables": [],
    }

    try:
        for name, config in CATALOGS.items():
            print(f"Converting {name}...", flush=True)

            result = convert_catalog(
                name,
                config,
                source_dir,
                output_dir,
                data_dir,
            )

            manifest["tables"].append(result)

            print(
                f"  OK: {result['exported_records']} records",
                flush=True,
            )

        manifest["status"] = "COMPLETED"

    except Exception as exc:
        manifest["status"] = "FAILED"
        manifest["error_type"] = type(exc).__name__
        raise

    finally:
        manifest["completed_at"] = datetime.now(UTC).isoformat()

        manifest["total_tables"] = len(manifest["tables"])

        manifest["total_records"] = sum(
            table["exported_records"] for table in manifest["tables"]
        )

        manifest_path = manifest_dir / f"catalogs_{run_id}.json"

        manifest_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        print("Manifest:", manifest_path)

    print("Total catalogs:", manifest["total_tables"])
    print("Total records:", manifest["total_records"])
    print("SUCCESS: Catalog conversion completed.")


if __name__ == "__main__":
    main()
