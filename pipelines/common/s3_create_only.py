"""Create immutable byte objects across the Glue and project S3 SDKs."""

import hashlib
import random
import time
from base64 import b64encode

from botocore.config import Config
from botocore.exceptions import ClientError

_CREATE_ONLY = "ceiba_create_only_put"


def _extract_condition(params, context, **kwargs):
    if params.get("IfNoneMatch") == "*":
        del params["IfNoneMatch"]
        context[_CREATE_ONLY] = True


def _restore_condition(params, context, **kwargs):
    if context.get(_CREATE_ONLY):
        params["headers"]["If-None-Match"] = "*"


def create_s3_client(session, **kwargs):
    """Configure a fresh client once, adapting only models missing IfNoneMatch."""
    s3 = session.client("s3", config=Config(signature_version="s3v4"), **kwargs)
    members = s3.meta.service_model.operation_model("PutObject").input_shape.members
    if "IfNoneMatch" not in members:
        events = s3.meta.events
        events.register(
            "before-parameter-build.s3.PutObject",
            _extract_condition,
            unique_id="ceiba-create-only-extract",
        )
        events.register(
            "before-call.s3.PutObject",
            _restore_condition,
            unique_id="ceiba-create-only-restore",
        )
    return s3


def put_create_only(s3, *, Body: bytes, **kwargs):
    """Write replayable bytes, retrying only conditional write conflicts."""
    if not isinstance(Body, bytes):
        raise TypeError("Create-only S3 writes require bytes")
    checksum = b64encode(hashlib.sha256(Body).digest()).decode("ascii")
    for attempt in range(3):
        try:
            return s3.put_object(
                Body=Body, IfNoneMatch="*", ChecksumSHA256=checksum, **kwargs
            )
        except ClientError as error:
            code = error.response["Error"]["Code"]
            if attempt == 2 or code not in {"ConditionalRequestConflict", "409"}:
                raise
            time.sleep(random.uniform(0, 0.1 * 2**attempt))
