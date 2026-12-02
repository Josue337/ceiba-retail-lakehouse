"""Test exact Bronze publication binding."""

from unittest.mock import Mock, patch

import pytest

from pipelines.silver.source_binding import (
    REFERENCE_FIELDS,
    require_publication_reference,
)


@pytest.fixture
def reference():
    return {
        "manifest_key": "bronze/test/_published.json",
        "manifest_version_id": "version-test",
        "manifest_sha256": "a" * 64,
    }


def test_matching_reference(reference):
    control = {
        **reference,
        "status": "PUBLISHED",
    }

    require_publication_reference(
        control,
        reference,
    )


@pytest.mark.parametrize("field", REFERENCE_FIELDS)
def test_reference_mismatch(reference, field):
    control = {
        **reference,
        field: "different",
    }

    with pytest.raises(
        ValueError,
        match=f"mismatch: {field}",
    ):
        require_publication_reference(
            control,
            reference,
        )


@pytest.mark.parametrize(
    "expected",
    [None, {}, [], {"manifest_key": "test"}],
)
def test_incomplete_reference(reference, expected):
    with pytest.raises(ValueError):
        require_publication_reference(
            reference,
            expected,
        )


def test_missing_control_reference(reference):
    with pytest.raises(ValueError, match="mismatch"):
        require_publication_reference(
            {},
            reference,
        )


def test_reader_blocks_unexpected_publication(reference):
    from pipelines.silver.bronze_reader import (
        read_bronze_publication,
    )

    s3 = Mock()

    control = {
        **reference,
        "manifest_version_id": "unexpected",
    }

    with patch(
        "pipelines.silver.bronze_reader.read_bronze_control",
        return_value=control,
    ):
        with pytest.raises(
            ValueError,
            match="reference mismatch",
        ):
            read_bronze_publication(
                s3,
                Mock(),
                "lote_01",
                "ceiba-test-bucket",
                "123456789012",
                expected_reference=reference,
            )

    s3.get_bucket_versioning.assert_not_called()
    s3.get_object.assert_not_called()
