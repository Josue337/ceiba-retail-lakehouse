"""Local Silver Parquet writing and verification."""

import re
from pathlib import Path

from pipelines.silver.contracts import CONTRACTS
from pipelines.silver.output_validation import CATALOG_TABLES


def write_local_outputs(spark, outputs, destination):
    """Write validated outputs to a new local directory."""
    if outputs.get("operational_validation_passed") is not True:
        raise ValueError("Silver operational validation required")

    operational = outputs["operational"]
    catalogs = outputs["catalogs"]

    if set(operational) != set(CONTRACTS):
        raise ValueError("Incomplete operational inventory")

    if set(catalogs) != CATALOG_TABLES:
        raise ValueError("Incomplete catalog inventory")

    root = Path(destination).resolve()

    if root.exists():
        raise ValueError("Output directory already exists")

    root.mkdir(parents=True, exist_ok=False)

    reports = []

    for group, tables in (
        ("operational", operational),
        ("catalogs", catalogs),
    ):
        for table, frame in sorted(tables.items()):
            if not re.fullmatch(r"[a-z_]+", table):
                raise ValueError("Invalid output table")

            target = root / group / table

            expected_count = frame.count()

            frame.write.mode("errorifexists").parquet(target.as_uri())

            restored = spark.read.parquet(target.as_uri())

            if restored.schema.simpleString() != frame.schema.simpleString():
                raise ValueError(f"Parquet schema mismatch: {table}")

            if restored.count() != expected_count:
                raise ValueError(f"Parquet count mismatch: {table}")

            if (
                frame.exceptAll(restored).limit(1).count()
                or restored.exceptAll(frame).limit(1).count()
            ):
                raise ValueError(f"Parquet content mismatch: {table}")

            reports.append(
                {
                    "group": group,
                    "table": table,
                    "rows": expected_count,
                    "schema": frame.schema.jsonValue(),
                    "path": str(target.relative_to(root)),
                }
            )

    return {
        "tables": reports,
        "total_rows": sum(report["rows"] for report in reports),
        "local_write_verified": True,
        "publication_ready": False,
    }
