"""Convert the supplied Excel catalogs to UTF-8 CSV for Landing crawlers.

Run with: uv run --with openpyxl==3.1.5 python scripts/convert_catalogs.py
  --input <catalogos> --output <new-directory>
The source files are never changed. No rows are filtered by period.
"""

import argparse
import csv
import hashlib
import json
import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook

CATALOGS = {
    "divipola_geografia": {"sheet": "DIVIPOLA", "header": 4, "columns": 7},
    "festivos_colombia": {"sheet": "Festivos", "header": 1, "columns": 3},
    "metas_venta": {"sheet": "Metas 2025-2026", "header": 3, "columns": 26},
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def cell_text(value):
    if value is None:
        return ""
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, (Decimal, int, float)):
        return str(value)
    return str(value)


def rows_from_book(source, name):
    config = CATALOGS[name]
    book = load_workbook(source, read_only=True, data_only=True)
    if book.sheetnames != [config["sheet"]]:
        raise ValueError(f"Unexpected sheets in {name}")
    sheet = book.active
    rows = list(sheet.values)
    if len(rows) < config["header"] or sheet.max_column != config["columns"]:
        raise ValueError(f"Unexpected shape in {name}")
    header = rows[config["header"] - 1]
    if any(value is None for value in header):
        raise ValueError(f"Incomplete header in {name}")
    output = [[cell_text(value) for value in header]]
    for line, row in enumerate(rows[config["header"] :], config["header"] + 1):
        if all(value is None for value in row):
            continue
        if len(row) != config["columns"]:
            raise ValueError(f"Invalid row width in {name}, row {line}")
        converted = [cell_text(value) for value in row]
        if name == "divipola_geografia":
            for index, width in ((0, 2), (2, 5)):
                code = converted[index]
                if not re.fullmatch(r"\d{1," + str(width) + r"}", code):
                    raise ValueError(f"Invalid DANE code at row {line}")
                converted[index] = code.zfill(width)
        if name == "metas_venta":
            if not converted[0]:
                raise ValueError(f"Missing store at row {line}")
            for amount in converted[2:]:
                if amount and not re.fullmatch(r"\d+(\.\d{1,2})?", amount):
                    raise ValueError(f"Invalid target at row {line}")
        output.append(converted)
    book.close()
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    source_dir = args.input.resolve()
    destination = args.output.resolve()
    if destination.exists():
        raise ValueError("Output already exists; catalogs are immutable")
    if destination == source_dir or destination in source_dir.parents:
        raise ValueError("Input and output must be separate")
    generated = {}
    destination.mkdir(parents=True)
    try:
        for name in CATALOGS:
            source = source_dir / f"{name}.xlsx"
            rows = rows_from_book(source, name)
            target = destination / f"{name}.csv"
            with target.open("w", encoding="utf-8", newline="") as stream:
                csv.writer(stream).writerows(rows)
            generated[name] = {
                "source_sha256": digest(source),
                "csv_sha256": digest(target),
                "rows": len(rows) - 1,
            }
        (destination / "_manifest.json").write_text(
            json.dumps(generated, indent=2) + "\n", encoding="utf-8"
        )
        print(json.dumps(generated))
    except Exception:
        for item in destination.iterdir():
            item.unlink()
        destination.rmdir()
        raise


if __name__ == "__main__":
    main()
