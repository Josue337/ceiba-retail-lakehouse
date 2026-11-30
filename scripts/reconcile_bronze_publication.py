"""Read-only check of all 17 published Bronze manifests and S3 Parquet keys.

This verifies publication metadata, not Parquet row contents. The Glue job
performs the row counts while writing and reading back each source.
"""

import argparse
import hashlib
import json
from pathlib import Path

import boto3

CONTRACT = (
    Path(__file__).parents[1] / "pipelines/ingestion/schemas/landing_contract.json"
)


def reconcile(s3, bucket, contract_bytes, source="all"):
    contract = json.loads(contract_bytes)
    if source != "all" and source not in contract["sources"]:
        raise ValueError(f"Unknown source: {source}")
    canonical = json.dumps(contract, sort_keys=True, separators=(",", ":")).encode()
    digest = hashlib.sha256(canonical).hexdigest()
    report = {"sources": {}, "total_rows": 0}
    names = sorted(contract["sources"]) if source == "all" else [source]
    for name in names:
        spec = contract["sources"][name]
        source_key = spec["relative_path"]
        landing_object = s3.head_object(
            Bucket=bucket, Key=source_key, ChecksumMode="ENABLED"
        )
        checksum = landing_object.get("ChecksumSHA256")
        if not checksum:
            raise ValueError(f"Missing Landing checksum: {name}")
        prefix = f"bronze/fuente={name}/lote={spec['batch_id']}/"
        marker = json.loads(
            s3.get_object(Bucket=bucket, Key=f"{prefix}_published.json")["Body"].read()
        )
        expected_identity = {
            "contract_sha256": digest,
            "landing_key": source_key,
            "landing_checksum_sha256_base64": checksum,
            "source": name,
            "batch_id": spec["batch_id"],
            "expected_records": spec["expected_records"],
        }
        if (
            marker.get("identity") != expected_identity
            or marker.get("rows") != spec["expected_records"]
            or marker.get("parquet_uri") != f"s3://{bucket}/{prefix}"
        ):
            raise ValueError(f"Bronze manifest mismatch: {name}")
        objects = s3.list_objects_v2(Bucket=bucket, Prefix=prefix, MaxKeys=1000)
        if not any(
            obj["Key"].endswith(".parquet") for obj in objects.get("Contents", [])
        ):
            raise ValueError(f"No Parquet objects published: {name}")
        report["sources"][name] = spec["expected_records"]
        report["total_rows"] += spec["expected_records"]
    expected_total = sum(
        contract["sources"][name]["expected_records"] for name in names
    )
    if len(report["sources"]) != len(names) or report["total_rows"] != expected_total:
        raise ValueError("Bronze publication total mismatch")
    report["status"] = "manifest_reconciled"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--source", default="all")
    parser.add_argument("--profile")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    session = boto3.Session(profile_name=args.profile, region_name="us-east-2")
    report = reconcile(
        session.client("s3"), args.bucket, CONTRACT.read_bytes(), args.source
    )
    encoded = json.dumps(report, indent=2) + "\n"
    if args.report:
        args.report.write_text(encoded, encoding="utf-8")
    print(encoded)


if __name__ == "__main__":
    main()
