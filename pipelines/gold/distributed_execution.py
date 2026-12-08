"""Use the exact committed Silver version for distributed Gold execution."""

import re
from functools import partial

from pipelines.bronze.incremental_manifest import validate_version_id
from pipelines.common.publication_identity import (
    build_identity,
    publication_fingerprint,
    require_hex,
)
from pipelines.common.versioned_output import put_manifest
from pipelines.gold.hmac_secret import read_hmac_secret
from pipelines.gold.materialization import (
    PHYSICAL_VERSION,
    materialize,
    verify_physical,
)
from pipelines.gold.publication_manifest import check_receipt, read_version
from pipelines.silver.execution import (
    INVENTORY,
    canonical_json,
    gold_inputs,
    read_current,
)
from pipelines.silver.materialization import (
    MAX_COPY_BYTES,
    copy_exact_object,
    require_empty_prefix,
    verify_staging,
)


def validate_manifest(config, manifest, current, run):
    execution = require_hex(manifest["execution_id"], 32, "Silver execution")
    prefix = f"silver/runs/execution_id={execution}/"
    if (
        config.manifest_key != f"{prefix}_published.json"
        or manifest["schema_version"] != "1.0.0"
        or manifest["stage"] != "silver"
        or run["owner_token"] != execution
        or manifest["fingerprint"] != current["fingerprint"]
        or manifest["identity"] != run["identity"]
        or publication_fingerprint(manifest["identity"]) != current["fingerprint"]
        or manifest["identity"].get("stage") != "silver"
        or manifest["identity"].get("bucket") != config.bucket
        or manifest["identity"].get("bucket_owner") != config.bucket_owner
        or manifest["generation"] != current["generation"]
    ):
        raise ValueError("Unverified Silver publication")

    expected = {(group, table) for group, names in INVENTORY.items() for table in names}
    seen = set()
    for report in manifest["tables"]:
        pair = (report["group"], report["table"])
        folder = f"{prefix}{'/'.join(pair)}/"
        if (
            pair not in expected
            or pair in seen
            or type(report["rows"]) is not int
            or report["rows"] < 0
            or not report["objects"]
        ):
            raise ValueError("Invalid Silver table report")
        seen.add(pair)
        keys = set()
        for entry in report["objects"]:
            key = entry["key"]
            if (
                not key.startswith(folder)
                or not re.fullmatch(r"[A-Za-z0-9_.-]+\.parquet", key[len(folder) :])
                or key in keys
                or type(entry["size_bytes"]) is not int
                or not 0 < entry["size_bytes"] <= MAX_COPY_BYTES
                or not re.fullmatch(r'"[a-f0-9]{32}(?:-[0-9]+)?"', entry["etag"])
            ):
                raise ValueError("Invalid Silver Parquet object")
            validate_version_id(entry["version_id"])
            keys.add(key)
    if seen != expected or manifest["total_rows"] != sum(
        report["rows"] for report in manifest["tables"]
    ):
        raise ValueError("Incomplete Silver publication")


def stage_source(spark, s3, config, manifest):
    prefix = f"artifacts/temp/gold/execution_id={config.execution_id}/"
    bucket, owner = config.bucket, config.bucket_owner
    require_empty_prefix(s3, bucket, owner, prefix)
    tables = {group: {} for group in INVENTORY}
    staging = {"prefix": prefix, "tables": []}
    for report in manifest["tables"]:
        group, table = report["group"], report["table"]
        objects = [
            copy_exact_object(
                s3,
                bucket,
                owner,
                entry,
                f"{prefix}{group}/{table}/part-{index}.parquet",
            )
            for index, entry in enumerate(report["objects"])
        ]
        staging["tables"].append({"objects": objects})
        frame = spark.read.parquet(
            *[f"s3://{bucket}/{entry['key']}" for entry in objects]
        )
        fields = [(field.name, field.dataType.jsonValue()) for field in frame.schema]
        expected = [
            (field["name"], field["type"]) for field in report["schema"]["fields"]
        ]
        if fields != expected or frame.count() != report["rows"]:
            raise ValueError(f"Invalid staged Silver data: {table}")
        tables[group][table] = frame
    verify_staging(s3, bucket, owner, staging)
    return gold_inputs(tables), staging


def read_silver(s3, config, silver_store, reference):
    current, run = read_current(silver_store)
    if current["output_manifest"] != reference:
        raise ValueError("Silver publication is no longer current")
    manifest = read_version(s3, config, reference)
    validate_manifest(config, manifest, current, run)
    return current, manifest


def require_versioned_bucket(s3, config):
    if (
        s3.get_bucket_versioning(
            Bucket=config.bucket, ExpectedBucketOwner=config.bucket_owner
        ).get("Status")
        != "Enabled"
    ):
        raise ValueError("Gold requires bucket versioning")


def run_gold(
    spark,
    s3,
    secrets_client,
    connection,
    config,
    silver_store,
    control,
    *,
    backfill=None,
    monthly_aggregates_version=None,
):
    from pipelines.gold.execution import publish_gold

    if control.store.table_name != config.control_table:
        raise ValueError("Gold control table differs from runtime")
    options = control.identity["gold"]
    if control.owner != config.execution_id or control.identity != build_identity(
        config,
        expected_generation=control.identity["expected_generation"],
        expected_predecessor=control.identity["expected_predecessor"],
        gold_options=options,
    ):
        raise ValueError("Gold execution is not bound to the owner and inputs")

    staging = None
    reference = {
        "manifest_key": config.manifest_key,
        "manifest_version_id": config.manifest_version_id,
        "manifest_sha256": config.manifest_sha256,
    }

    def check_current():
        current, _ = read_current(silver_store)
        if current["output_manifest"] != reference:
            raise ValueError("Silver publication is no longer current")
        return current

    def read():
        nonlocal staging
        _, manifest = read_silver(s3, config, silver_store, reference)
        tables, staging = stage_source(spark, s3, config, manifest)
        return manifest, tables

    def verify():
        check_current()
        verify_staging(s3, config.bucket, config.bucket_owner, staging)

    def transform(tables):
        from pipelines.gold.pipeline import transform_gold

        secret = read_hmac_secret(
            secrets_client,
            options["hmac_secret_id"],
            version_id=options["hmac_secret_version_id"],
        )
        return transform_gold(spark, tables, secret, options["timestamp_basis"])

    def save(receipt, body):
        check_receipt(receipt, body)
        return put_manifest(s3, config, receipt["manifest_key"], canonical_json(body))

    def verify_output(receipt, body, stored=None):
        check_receipt(receipt, body)
        if (
            body["identity"] != control.identity
            or body["fingerprint"] != control.fingerprint
        ):
            raise ValueError("Gold receipt differs from the approved publication")
        if body["schema_version"] == PHYSICAL_VERSION:
            verify_physical(s3, config, body)
        elif body["schema_version"] != "1.0.0":
            raise ValueError("Unsupported Gold publication schema")
        if stored is not None and read_version(s3, config, stored) != body:
            raise ValueError("Stored manifest differs from PostgreSQL receipt")

    require_versioned_bucket(s3, config)
    write = partial(materialize, spark, s3, config)
    if backfill is not None:
        from pipelines.gold.backfill import backfill_generation_one

        return backfill_generation_one(
            connection,
            s3,
            config,
            control,
            backfill,
            read,
            transform,
            verify,
            write,
            check_current,
        )
    return publish_gold(
        connection,
        control,
        read,
        transform,
        verify,
        save,
        materialize=write,
        verify_output=verify_output,
        monthly_aggregates_version=monthly_aggregates_version,
    )
