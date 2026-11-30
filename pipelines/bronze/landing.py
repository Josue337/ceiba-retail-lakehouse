"""Contract-driven initial Bronze transform; S3 publication uses a manifest.

The job does not ingest Landing or create AWS resources. Glue receives an
existing bucket and role from infrastructure. A partition is marked published
    by a manifest object only after its Parquet is checked.
"""

import argparse
import hashlib
import json
from importlib.resources import files

import boto3
from botocore.exceptions import ClientError
from pyspark.sql import SparkSession
from pyspark.sql.types import StringType, StructField, StructType

from pipelines.bronze.historical import CONTRACTS, add_metadata, type_source

CONTRACT_PATH = files("pipelines.ingestion").joinpath(
    "schemas", "landing_contract.json"
)


def load_contract():
    data = CONTRACT_PATH.read_bytes()
    contract = json.loads(data)
    sources = contract["sources"]
    if (
        contract["version"] != "1.0.0"
        or len(sources) != 17
        or sum(s["expected_records"] for s in sources.values()) != 3872647
    ):
        raise ValueError("Unexpected Landing contract")
    if any(
        s["batch_id"] != ("historical" if name in CONTRACTS else "catalogs")
        for name, s in sources.items()
    ) or set(sources) != set(CONTRACTS) | {
        "divipola_geografia",
        "festivos_colombia",
        "metas_venta",
    }:
        raise ValueError("Unexpected Landing source or batch identifier")
    for name in CONTRACTS:
        actual = [c["name"] for c in sources[name]["columns"]]
        expected = [f["name"] for f in CONTRACTS[name]["fields"]]
        if actual != expected:
            raise ValueError(f"Landing and Bronze schema differ: {name}")
    # A semantic digest stays stable across Windows/Linux checkout line endings.
    canonical = json.dumps(contract, sort_keys=True, separators=(",", ":")).encode()
    return contract, hashlib.sha256(canonical).hexdigest()


def source_schema(spec):
    return StructType(
        [StructField(column["name"], StringType(), True) for column in spec["columns"]]
    )


def read_landing(spark, uri, contract, spec):
    schema = source_schema(spec)
    return (
        spark.read.schema(schema)
        .option("header", str(contract["header"]).lower())
        .option("encoding", contract["encoding"])
        .option("sep", contract["delimiter"])
        .option("quote", contract["quote"])
        .option("escape", contract["quote"])
        .option("nullValue", contract["null_marker"])
        .option("multiLine", str(contract["multiline"]).lower())
        .option("enforceSchema", "false")
        .option("mode", "FAILFAST")
        .csv(uri)
    )


def transform(spark, raw, name, spec, partition_date):
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    spark.conf.set("spark.sql.ansi.enabled", "true")
    source_names = (
        [f["name"] for f in CONTRACTS[name]["fields"]]
        if name in CONTRACTS
        else [column["name"] for column in spec["columns"]]
    )
    if raw.columns != source_names:
        raise ValueError(f"Column mismatch: {name}")
    data = type_source(raw, name) if name in CONTRACTS else raw
    return add_metadata(
        data,
        name,
        partition_date,
        origin=spec["origin"],
        batch=spec["batch_id"],
        fields=source_names,
        ingestion_type="date",
    )


def head_checksum(s3, bucket, key):
    response = s3.head_object(Bucket=bucket, Key=key, ChecksumMode="ENABLED")
    checksum = response.get("ChecksumSHA256")
    if not checksum:
        raise ValueError(f"Landing checksum unavailable: {key}")
    return checksum


def publish_source(
    spark, s3, bucket, name, spec, contract, contract_hash, resume_existing=False
):
    key = spec["relative_path"]
    if not key.startswith(f"landing/fuente={name}/") or ".." in key:
        raise ValueError("Invalid Landing path")
    source_checksum = head_checksum(s3, bucket, key)
    identity = {
        "contract_sha256": contract_hash,
        "landing_key": key,
        "landing_checksum_sha256_base64": source_checksum,
        "source": name,
        "batch_id": spec["batch_id"],
        "expected_records": spec["expected_records"],
    }
    identity_bytes = json.dumps(identity, sort_keys=True).encode()
    run_id = hashlib.sha256(identity_bytes).hexdigest()[:24]
    prefix = f"bronze/fuente={name}/lote={spec['batch_id']}"
    manifest_key = f"{prefix}/_published.json"
    try:
        existing = json.loads(
            s3.get_object(Bucket=bucket, Key=manifest_key)["Body"].read()
        )
    except ClientError as error:
        if error.response["Error"]["Code"] not in {"NoSuchKey", "404"}:
            raise
        existing = None
    if existing is not None:
        if existing["identity"] != identity:
            raise ValueError(f"Published source differs: {name}")
        return {"source": name, "status": "already_processed", "rows": existing["rows"]}

    # A previous run may have completed Spark's write but failed to publish the
    # marker. Recovery requires an explicit operator choice and a full data
    # comparison; Spark on S3 does not always create an _SUCCESS object.
    objects = s3.list_objects_v2(Bucket=bucket, Prefix=f"{prefix}/", MaxKeys=1)
    completed_write = bool(objects.get("Contents"))
    if completed_write and not resume_existing:
        raise ValueError(f"Unpublished Bronze partition needs review: {name}")

    raw = read_landing(spark, f"s3://{bucket}/{key}", contract, spec).cache()
    try:
        count = raw.count()
        if count != spec["expected_records"]:
            raise ValueError(f"Landing count mismatch: {name}")
        uri = f"s3://{bucket}/{prefix}/"
        data = transform(spark, raw, name, spec, contract["partition_value"])
        if not completed_write:
            data.write.mode("errorifexists").parquet(uri)
        published = spark.read.parquet(uri)
        written = published.count()
        if written != count or head_checksum(s3, bucket, key) != source_checksum:
            raise ValueError(f"Bronze verification failed: {name}")
        if completed_write and (
            # Parquet round trips can widen field nullability; field names,
            # types, and every row still need to match exactly.
            data.schema.simpleString() != published.schema.simpleString()
            or data.exceptAll(published).limit(1).count()
            or published.exceptAll(data).limit(1).count()
        ):
            raise ValueError(f"Unpublished Bronze data differs: {name}")
        manifest = {
            "identity": identity,
            "rows": written,
            "parquet_uri": uri,
            "run_id": run_id,
        }
        # Glue 5.0's bundled botocore does not accept IfNoneMatch on PutObject.
        # The Terraform job is serialized (max_concurrent_runs=1), and the
        # manifest is checked above before any write.
        s3.put_object(
            Bucket=bucket,
            Key=manifest_key,
            Body=json.dumps(manifest, sort_keys=True).encode(),
            ContentType="application/json",
            ServerSideEncryption="AES256",
        )
        return {"source": name, "status": "processed", "rows": written}
    finally:
        raw.unpersist()


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bucket", required=True)
    parser.add_argument(
        "--source", choices=[*load_contract()[0]["sources"], "all"], default="all"
    )
    parser.add_argument("--resume-existing", action="store_true")
    # Glue also passes its own job arguments (for example JOB_NAME and TempDir).
    args, glue_args = parser.parse_known_args(argv)
    if any(
        arg.startswith(("--bucket", "--source", "--resume-existing"))
        for arg in glue_args
    ):
        parser.error("Unknown Bronze argument")
    if not args.bucket or "/" in args.bucket:
        raise ValueError("Invalid bucket")
    if args.resume_existing and args.source == "all":
        parser.error("Recovery requires a single source")
    return args


def main():
    args = parse_args()
    contract, digest = load_contract()
    spark = SparkSession.builder.appName("ceiba-bronze-landing").getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")
    s3 = boto3.client("s3", region_name="us-east-2")
    try:
        names = sorted(contract["sources"]) if args.source == "all" else [args.source]
        total = 0
        for name in names:
            report = publish_source(
                spark,
                s3,
                args.bucket,
                name,
                contract["sources"][name],
                contract,
                digest,
                resume_existing=args.resume_existing,
            )
            total += report["rows"]
            print(json.dumps(report), flush=True)
        if args.source == "all" and total != contract["total_records"]:
            raise ValueError("Bronze total count mismatch")
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
