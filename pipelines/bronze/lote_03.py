"""Distribute authorized September CSV records using the operational schema."""

from pipelines.bronze.historical import CONTRACTS, add_metadata
from pipelines.ingestion.september_contract import (
    SEPTEMBER_CONTRACT,
    convert_rows,
    regional_rows,
)


def transform_september(spark, sources, manifest, distribute_rows):
    profile = manifest["regional_profile"]
    results = {}
    for entry in manifest["files"]:
        name = entry["name"]
        spec = SEPTEMBER_CONTRACT["files"][name]
        table = spec["table"]
        fields = CONTRACTS[table]["fields"]
        rows = list(regional_rows(sources[name], name, profile))
        if len(rows) != entry["records"]:
            raise ValueError(f"September CSV count mismatch: {name}")

        def convert_partition(partition, spec=spec, fields=fields):
            return convert_rows(partition, spec, fields, profile)

        schema = ", ".join(f"{field['name']} {field['spark_type']}" for field in fields)
        raw = spark.createDataFrame(
            distribute_rows(spark, rows).mapPartitions(convert_partition), schema
        )
        typed = add_metadata(
            raw, table, manifest["ingested_at"], origin="archivo", batch="03"
        )
        # Materialize business values as well as the count: malformed rows fail
        # before the writer starts making visible run objects.
        if (
            typed.selectExpr("count(_hash_registro) AS rows").first().rows
            != entry["records"]
        ):
            raise ValueError(f"September Bronze output count mismatch: {table}")
        results[table] = typed
    return results
