"""Validate and stage the versioned inventory of historical Bronze."""

import re

from pipelines.bronze.incremental_manifest import validate_version_id
from pipelines.silver.materialization import (
    MAX_COPY_BYTES,
    copy_exact_object,
    require_empty_prefix,
    verify_staging,
)


def validate_inventory(inventory):
    from pipelines.bronze.landing import load_contract

    contract, digest = load_contract()
    sources = contract["sources"]
    if (
        not isinstance(inventory, dict)
        or set(inventory) != {"schema_version", "stage", "contract_sha256", "sources"}
        or inventory["schema_version"] != "1.0.0"
        or inventory["stage"] != "bronze-historical-inventory"
        or inventory["contract_sha256"] != digest
        or not isinstance(inventory["sources"], dict)
        or set(inventory["sources"]) != set(sources)
    ):
        raise ValueError("Invalid historical Bronze inventory")

    for name, spec in sources.items():
        report = inventory["sources"][name]
        prefix = f"bronze/fuente={name}/lote={spec['batch_id']}/"
        if (
            not isinstance(report, dict)
            or set(report) != {"rows", "objects"}
            or type(report["rows"]) is not int
            or report["rows"] != spec["expected_records"]
            or not isinstance(report["objects"], list)
            or not report["objects"]
        ):
            raise ValueError(f"Invalid historical source report: {name}")

        keys = set()
        for entry in report["objects"]:
            if not isinstance(entry, dict) or set(entry) != {
                "key",
                "version_id",
                "size_bytes",
                "etag",
            }:
                raise ValueError(f"Invalid historical object: {name}")

            key = entry["key"]
            if (
                not isinstance(key, str)
                or not key.startswith(prefix)
                or not re.fullmatch(r"[A-Za-z0-9_.-]+\.parquet", key[len(prefix) :])
                or key in keys
                or type(entry["size_bytes"]) is not int
                or not 0 < entry["size_bytes"] <= MAX_COPY_BYTES
                or not isinstance(entry["etag"], str)
                or not re.fullmatch(r'"[a-f0-9]{32}(?:-[0-9]+)?"', entry["etag"])
            ):
                raise ValueError(f"Invalid historical object metadata: {name}")
            validate_version_id(entry["version_id"])
            keys.add(key)

    return inventory["sources"]


def materialize_historical(s3, config, inventory):
    sources = validate_inventory(inventory)
    bucket, owner = config.bucket, config.bucket_owner
    prefix = f"silver/_staging/execution_id={config.execution_id}/lote=historical/"
    require_empty_prefix(s3, bucket, owner, prefix)
    paths = {}
    reports = []
    for name, report in sorted(sources.items()):
        copies = [
            copy_exact_object(
                s3,
                bucket,
                owner,
                entry,
                f"{prefix}fuente={name}/part-{index:08d}.parquet",
            )
            for index, entry in enumerate(report["objects"])
        ]
        paths[name] = [f"s3://{bucket}/{entry['key']}" for entry in copies]
        reports.append({"table": name, "objects": copies})
    staged = {"prefix": prefix, "tables": reports}
    verify_staging(s3, bucket, owner, staged)
    return paths, staged
