"""Unit tests for incremental Landing manifest validation."""

import hashlib

import pytest

from pipelines.bronze.incremental_manifest import (
    expected_manifest_key,
    validate_batch_id,
    validate_sha256,
    verify_checksum,
)


@pytest.mark.parametrize("batch_id", ["01", "02"])
def test_allowed_batches(batch_id):
    validate_batch_id(batch_id)


@pytest.mark.parametrize("batch_id", ["03", "04", "", "historical"])
def test_reject_unsupported_batches(batch_id):
    with pytest.raises(ValueError, match="Unsupported incremental batch"):
        validate_batch_id(batch_id)


@pytest.mark.parametrize("batch_id", ["01", "02"])
def test_expected_manifest_key(batch_id):
    assert expected_manifest_key(batch_id) == (
        f"artifacts/manifests/incremental/lote={batch_id}/_published.json"
    )


def test_valid_sha256():
    validate_sha256("a" * 64)


@pytest.mark.parametrize(
    "digest",
    ["", "abc", "g" * 64, "A" * 64, None],
)
def test_invalid_sha256(digest):
    with pytest.raises(ValueError, match="Invalid SHA-256 digest"):
        validate_sha256(digest)


def test_verify_matching_checksum():
    content = b"Ceiba Retail Lakehouse"
    digest = hashlib.sha256(content).hexdigest()

    verify_checksum(content, digest)


def test_reject_modified_content():
    original = b"Ceiba Retail Lakehouse"
    modified = b"Modified content"
    digest = hashlib.sha256(original).hexdigest()

    with pytest.raises(ValueError, match="SHA-256 checksum mismatch"):
        verify_checksum(modified, digest)
