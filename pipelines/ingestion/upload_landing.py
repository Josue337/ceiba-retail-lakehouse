"""Upload validated historical data and catalogs to S3 Landing."""

import argparse
import base64
import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import boto3
from botocore.exceptions import ClientError
from dotenv import load_dotenv

EXPECTED_MANIFESTS = {
    "historical": (14, 3872362),
    "catalogs": (3, 285),
}


def sha256_file(path: Path) -> str:
    """Calculate SHA-256 for a local file."""
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def checksum_base64(digest: str) -> str:
    """Convert hexadecimal SHA-256 to S3 checksum format."""
    return base64.b64encode(bytes.fromhex(digest)).decode("ascii")


def load_manifest(
    data_dir: Path,
    batch: str,
    run_id: str,
) -> tuple:
    """Load and validate a completed ingestion manifest."""
    path = data_dir / "staging" / "manifests" / f"{batch}_{run_id}.json"

    manifest = json.loads(path.read_text(encoding="utf-8"))

    expected_tables, expected_records = EXPECTED_MANIFESTS[batch]

    if manifest["status"] != "COMPLETED":
        raise ValueError("Manifest is not completed")

    if manifest["run_id"] != run_id:
        raise ValueError("Unexpected run ID")

    if len(manifest["tables"]) != expected_tables:
        raise ValueError("Unexpected number of tables")

    if manifest["total_tables"] != expected_tables:
        raise ValueError("Invalid manifest table count")

    if manifest["total_records"] != expected_records:
        raise ValueError("Unexpected record count")

    seen = set()
    total_records = 0

    for table in manifest["tables"]:
        name = table["table"]

        if name in seen:
            raise ValueError(f"Duplicate source: {name}")

        seen.add(name)

        local_file = (data_dir / table["file"]).resolve()

        if not local_file.is_relative_to(data_dir):
            raise ValueError("Invalid local file path")

        if not local_file.is_file():
            raise FileNotFoundError(name)

        if local_file.stat().st_size != table["size_bytes"]:
            raise ValueError(f"Size mismatch: {name}")

        if sha256_file(local_file) != table["sha256"]:
            raise ValueError(f"Checksum mismatch: {name}")

        if not (
            table["expected_records"]
            == table["source_records"]
            == table["exported_records"]
        ):
            raise ValueError(f"Count mismatch: {name}")

        total_records += table["exported_records"]

    if total_records != expected_records:
        raise ValueError("Invalid total records")

    return path, manifest


def verify_remote(
    s3,
    bucket: str,
    key: str,
    size: int,
    digest: str,
) -> dict:
    """Verify remote size and SHA-256 checksum."""
    response = s3.head_object(
        Bucket=bucket,
        Key=key,
        ChecksumMode="ENABLED",
    )

    if response["ContentLength"] != size:
        raise ValueError(f"Remote size mismatch: {key}")

    if response.get("ChecksumSHA256") != checksum_base64(digest):
        raise ValueError(f"Remote checksum mismatch: {key}")

    if response.get("ServerSideEncryption") != "AES256":
        raise ValueError(f"Unexpected encryption: {key}")

    return response


def upload_file(
    s3,
    bucket: str,
    key: str,
    path: Path,
    digest: str,
    content_type: str,
    metadata: dict,
) -> dict:
    """Upload without overwriting an existing object."""
    size = path.stat().st_size

    try:
        with path.open("rb") as file:
            s3.put_object(
                Bucket=bucket,
                Key=key,
                Body=file,
                ContentLength=size,
                ContentType=content_type,
                ServerSideEncryption="AES256",
                ChecksumSHA256=checksum_base64(digest),
                IfNoneMatch="*",
                Metadata=metadata,
            )

        status = "UPLOADED"

    except ClientError as exc:
        code = exc.response["Error"]["Code"]

        if code not in {"PreconditionFailed", "412"}:
            raise

        status = "ALREADY_EXISTS"

    remote = verify_remote(s3, bucket, key, size, digest)

    return {
        "key": key,
        "size_bytes": size,
        "sha256": digest,
        "version_id": remote.get("VersionId"),
        "status": status,
    }


def main() -> None:
    """Upload both validated ingestion batches."""
    parser = argparse.ArgumentParser()

    parser.add_argument("--historical-run", required=True)
    parser.add_argument("--catalogs-run", required=True)
    parser.add_argument("--execute", action="store_true")

    args = parser.parse_args()

    os.umask(0o077)
    load_dotenv(".env", interpolate=False)

    data_dir = Path(os.environ["DATA_DIR"]).resolve()
    bucket = os.environ["S3_LAKEHOUSE_BUCKET"]

    manifests = [
        load_manifest(data_dir, "historical", args.historical_run),
        load_manifest(data_dir, "catalogs", args.catalogs_run),
    ]

    objects = []

    for _, manifest in manifests:
        ingestion_date = manifest["ingestion_date"]

        for table in manifest["tables"]:
            name = table["table"]

            key = f"landing/fuente={name}/fecha_ingesta={ingestion_date}/{name}.csv"

            objects.append(
                {
                    "key": key,
                    "path": data_dir / table["file"],
                    "sha256": table["sha256"],
                    "records": table["exported_records"],
                    "run_id": manifest["run_id"],
                    "batch_id": manifest["batch_id"],
                }
            )

    if len({obj["key"] for obj in objects}) != 17:
        raise ValueError("Duplicate destination keys")

    total_records = sum(obj["records"] for obj in objects)

    if total_records != 3872647:
        raise ValueError("Unexpected consolidated count")

    print("Files validated:", len(objects))
    print("Total records:", total_records)

    if not args.execute:
        for obj in objects:
            print("DRY RUN:", obj["key"])

        print("SUCCESS: Dry run completed. No uploads.")
        return

    session = boto3.Session(
        profile_name=os.environ["AWS_PROFILE"],
        region_name=os.environ["AWS_REGION"],
    )

    s3 = session.client("s3")
    s3.head_bucket(Bucket=bucket)

    results = []

    for obj in objects:
        result = upload_file(
            s3,
            bucket,
            obj["key"],
            obj["path"],
            obj["sha256"],
            "text/csv",
            {
                "sha256": obj["sha256"],
                "records": str(obj["records"]),
                "run-id": obj["run_id"],
                "batch-id": obj["batch_id"],
            },
        )

        result["records"] = obj["records"]
        results.append(result)

        print(
            f"{result['status']}: {obj['key']}",
            flush=True,
        )

    for path, manifest in manifests:
        key = f"artifacts/manifests/{path.name}"

        upload_file(
            s3,
            bucket,
            key,
            path,
            sha256_file(path),
            "application/json",
            {"run-id": manifest["run_id"]},
        )

        print("MANIFEST VERIFIED:", path.name)

    report = {
        "status": "COMPLETED",
        "completed_at": datetime.now(UTC).isoformat(),
        "total_files": len(results),
        "total_records": total_records,
        "total_bytes": sum(result["size_bytes"] for result in results),
        "objects": results,
    }

    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")

    report_path = (
        data_dir / "staging" / "manifests" / f"landing_upload_{timestamp}.json"
    )

    report_path.write_text(
        json.dumps(report, indent=2),
        encoding="utf-8",
    )

    upload_file(
        s3,
        bucket,
        f"artifacts/manifests/{report_path.name}",
        report_path,
        sha256_file(report_path),
        "application/json",
        {},
    )

    print("Upload report:", report_path)
    print("Total files:", len(results))
    print("Total records:", total_records)
    print("SUCCESS: Landing upload completed.")


if __name__ == "__main__":
    main()
