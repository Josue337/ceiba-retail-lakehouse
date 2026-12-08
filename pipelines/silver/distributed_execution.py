"""Coordinate Silver once the deployment authority supplies approved inputs."""

import logging
from contextlib import ExitStack

from pyspark import StorageLevel

from pipelines.common.publication_identity import build_identity
from pipelines.common.versioned_output import put_manifest
from pipelines.silver.execution import canonical_json, validate_candidates
from pipelines.silver.historical_inventory import materialize_historical
from pipelines.silver.invoker import require_empty_quarantine
from pipelines.silver.materialization import verify_staging
from pipelines.silver.pipeline import prepare_from_bronze
from pipelines.silver.s3_outputs import inventory_objects, write_s3_outputs

logger = logging.getLogger(__name__)


def unpersist_family_frame(frame):
    try:
        frame.unpersist()
    except Exception:
        # Spark may already be stopping. A cleanup error must not hide the
        # primary exception or strand a successfully written manifest.
        logger.warning("Could not unpersist a Silver family DataFrame")


def retain_family_frame(resources, frame):
    """Retain a shared family relation until the publication attempt finishes."""
    resources.callback(unpersist_family_frame, frame)
    frame.persist(StorageLevel.MEMORY_AND_DISK)


def run_silver(spark, s3, bronze_control, config, control, inputs):
    """Internal runner. The Glue CLI remains gated pending deployment review."""
    require_empty_quarantine(inputs["quarantine_authorization"])
    if control.store.table_name != config.control_table:
        raise ValueError("Silver control table differs from runtime")
    if control.owner != config.execution_id or control.identity != build_identity(
        config,
        expected_generation=control.identity["expected_generation"],
        expected_predecessor=control.identity["expected_predecessor"],
    ):
        raise ValueError("Silver execution is not bound to the owner and inputs")

    claim = control.claim()
    if claim["status"] != "CLAIMED":
        return claim
    token = claim["fencing_token"]

    def renew():
        control.renew(token)

    resources = ExitStack()
    try:
        status = s3.get_bucket_versioning(
            Bucket=config.bucket,
            ExpectedBucketOwner=config.bucket_owner,
        ).get("Status")
        if status != "Enabled":
            raise ValueError("Silver requires bucket versioning")
        paths, historical = materialize_historical(
            s3,
            config,
            inputs["bronze_manifests"]["historical"],
        )
        renew()
        sources = inputs["input_manifest"]["sources"]
        candidates = prepare_from_bronze(
            spark,
            s3,
            bronze_control,
            config.bucket,
            config.bucket_owner,
            paths,
            expected_references={
                batch: reference
                for batch, reference in sources.items()
                if batch != "historical"
            },
            september_approval_sha256=inputs["input_manifest"].get(
                "september_approval_sha256"
            ),
            execution_id=control.owner,
            retain_family_frame=lambda frame: retain_family_frame(resources, frame),
        )
        outputs, quarantine = validate_candidates(
            spark,
            candidates,
            inputs["quarantine_authorization"],
        )
        tables = write_s3_outputs(spark, s3, config, outputs, renew)
        for staged in (historical, *candidates["materializations"].values()):
            verify_staging(s3, config.bucket, config.bucket_owner, staged)
        for table in tables:
            prefix = f"{config.output_prefix}{table['group']}/{table['table']}/"
            if inventory_objects(s3, config, prefix) != table["objects"]:
                raise ValueError("Silver inventory changed before publication")
        manifest = {
            "schema_version": "1.0.0",
            "stage": "silver",
            "identity": control.identity,
            "fingerprint": control.fingerprint,
            "generation": control.identity["expected_generation"] + 1,
            "execution_id": control.owner,
            "quarantine": quarantine,
            "release_approval": inputs["release_approval"],
            "bronze_sources": sources,
            "quarantine_authorization": inputs["input_manifest"][
                "quarantine_authorization"
            ],
            "tables": tables,
            "total_rows": sum(table["rows"] for table in tables),
        }
        if "03" in sources:
            manifest["september_approval_sha256"] = inputs["input_manifest"][
                "september_approval_sha256"
            ]
        renew()
        reference = put_manifest(
            s3,
            config,
            f"{config.output_prefix}_published.json",
            canonical_json(manifest),
        )
    except Exception:
        control.fail(token, retryable=True)
        raise
    finally:
        resources.close()

    return {"status": "PUBLISHED", "current": control.complete(token, reference)}
