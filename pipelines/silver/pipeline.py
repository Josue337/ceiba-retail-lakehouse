"""Coordinate Silver candidate preparation and diagnostics."""

from pipelines.bronze.incremental_manifest import validate_sha256
from pipelines.silver.catalogs import normalize_catalogs
from pipelines.silver.consolidation import consolidate
from pipelines.silver.cross_batch import (
    compare_invoice_batches,
    summarize_comparison,
)
from pipelines.silver.final_families import select_family_candidates
from pipelines.silver.historical_reader import read_historical
from pipelines.silver.materialization import (
    materialize_batch,
    verify_staging,
)
from pipelines.silver.parquet_reader import (
    read_materialized_batch,
)


def prepare_candidates(
    historical, lote_01, lote_02, *, lote_03=None, retain_family_frame=None
):
    result = consolidate(
        historical["operational"],
        lote_01,
        lote_02,
        historical["catalogs"],
        lote_03=lote_03,
        retain_family_frame=retain_family_frame,
    )

    result["catalogs"] = normalize_catalogs(
        result.pop("catalogs_pending_normalization")
    )

    comparisons = compare_invoice_batches(result)

    result["cross_batch_comparison"] = comparisons

    result["cross_batch_summary"] = {
        name: summarize_comparison(frame) for name, frame in comparisons.items()
    }

    result["family_selection"] = select_family_candidates(
        result, retain_family_frame=retain_family_frame
    )

    result["publication_ready"] = False

    return result


def prepare_from_bronze(
    spark,
    s3,
    bronze_control,
    bucket,
    owner,
    historical_inventory,
    *,
    expected_references=None,
    september_approval_sha256=None,
    execution_id=None,
    retain_family_frame=None,
):
    if spark.conf.get("spark.sql.session.timeZone") != "UTC":
        raise ValueError("Spark session timezone must be UTC")

    if spark.conf.get("spark.sql.ansi.enabled") != "true":
        raise ValueError("Spark ANSI mode is required")

    numbers = ("01", "02")
    if september_approval_sha256 is not None:
        validate_sha256(september_approval_sha256)
        numbers += ("03",)
        if expected_references is None:
            raise ValueError("September requires exact Bronze references")
    if expected_references is not None:
        if set(expected_references) != set(numbers):
            raise ValueError("Incomplete incremental Bronze references")

        if execution_id is None:
            raise ValueError("Bound execution identity required")

    historical = read_historical(spark, historical_inventory)

    batches = {}
    materializations = {}

    for number in numbers:
        batch_id = f"lote_{number}"
        options = {}

        if expected_references is not None:
            options = {
                "execution_id": execution_id,
                "expected_reference": expected_references[number],
            }
        if number == "03":
            options["september_approval_sha256"] = september_approval_sha256

        staged = materialize_batch(
            s3,
            bronze_control,
            batch_id,
            bucket,
            owner,
            **options,
        )

        materializations[batch_id] = staged

        batches[batch_id] = read_materialized_batch(
            spark,
            s3,
            bucket,
            owner,
            staged,
        )

    result = prepare_candidates(
        historical,
        batches["lote_01"],
        batches["lote_02"],
        lote_03=batches.get("lote_03"),
        retain_family_frame=retain_family_frame,
    )

    for staged in materializations.values():
        verify_staging(s3, bucket, owner, staged)

    result["materializations"] = materializations
    result["publication_ready"] = False

    return result
