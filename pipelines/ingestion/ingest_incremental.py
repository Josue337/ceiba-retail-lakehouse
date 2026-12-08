"""Inspect or explicitly publish Ceiba Retail incremental Landing batches."""

import argparse
import json
import os
import re
import sys
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from pipelines.ingestion.incremental_publication import (
    Destination,
    failure_status,
    publish,
)
from pipelines.ingestion.incremental_source import (
    BATCHES,
    IngestionError,
    canonical_json,
    capture_september,
    digest,
    inspect_batch,
    september_authorization,
    unique_pairs,
    verify_september_authorization,
)
from pipelines.ingestion.september_contract import SEPTEMBER

AWS_REGION = "us-east-2"
BATCH_TABLE = "ceiba-retail-lakehouse-dev-batches"


def configured_destination(requested_bucket: str) -> Destination:
    destination = Destination(
        os.environ.get("CEIBA_LAKEHOUSE_BUCKET", ""),
        os.environ.get("CEIBA_LAKEHOUSE_OWNER", ""),
    )
    if requested_bucket != destination.bucket:
        raise IngestionError("UNAUTHORIZED_DESTINATION")
    return destination


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", required=True, choices=(*BATCHES, SEPTEMBER))
    parser.add_argument(
        "--data-dir", type=Path, default=Path.home() / "proyectos" / "ceiba-data"
    )
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--bucket")
    parser.add_argument("--profile", default="ceiba")
    parser.add_argument("--enable-september", action="store_true")
    parser.add_argument("--september-profile", type=Path)
    parser.add_argument("--september-approval-sha256")
    args = parser.parse_args(argv)

    if args.execute and not args.bucket:
        parser.error("--execute requires --bucket")

    try:
        approval = args.september_approval_sha256
        if args.batch == SEPTEMBER:
            if not args.enable_september or args.september_profile is None:
                raise IngestionError("SEPTEMBER_DISABLED")
            if (approval is not None or args.execute) and not re.fullmatch(
                r"[0-9a-f]{64}", approval or ""
            ):
                raise IngestionError("SEPTEMBER_AUTHORIZATION_REQUIRED")
            profile = json.loads(
                args.september_profile.read_bytes(), object_pairs_hook=unique_pairs
            )
            batch = capture_september(args.data_dir, profile, enabled=True)
            if approval is not None:
                verify_september_authorization(batch.identity(), approval)
        else:
            if args.enable_september or args.september_profile is not None or approval:
                raise IngestionError("UNEXPECTED_SEPTEMBER_CONFIGURATION")
            batch = inspect_batch(args.data_dir, args.batch)
        if args.execute:
            destination = configured_destination(args.bucket)
            # The lease margin accounts for these timeouts. It cannot bound
            # how long an in-flight operation takes to apply in DynamoDB.
            config = Config(
                connect_timeout=5, read_timeout=25, retries={"total_max_attempts": 1}
            )
            session = boto3.Session(profile_name=args.profile, region_name=AWS_REGION)
            s3 = session.client("s3", config=config)
            table = session.resource("dynamodb", config=config).Table(BATCH_TABLE)
            if approval is None:
                report = publish(batch, destination, s3, table)
            else:
                report = publish(
                    batch, destination, s3, table, approval_sha256=approval
                )
        elif args.batch == SEPTEMBER and approval is None:
            candidate = september_authorization(batch.identity())
            report = {
                **batch.report(),
                "status": "CAPTURED",
                "authorization_candidate": candidate,
                "candidate_sha256": digest(canonical_json(candidate)),
            }
        else:
            report = {**batch.report(), "status": "VALIDATED"}
    except IngestionError as error:
        print(str(error), file=sys.stderr)
        return 1
    except ClientError as error:
        print(failure_status(error)[1], file=sys.stderr)
        return 1
    except BotoCoreError:
        print("AWS_CLIENT_FAILURE", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError):
        print("INVALID_INGESTION_CONFIGURATION", file=sys.stderr)
        return 1

    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
