"""Tests for deterministic publication identities."""

from dataclasses import replace

import pytest

from pipelines.common.glue_runtime import RuntimeConfig
from pipelines.common.publication_identity import (
    build_identity,
    publication_fingerprint,
)


@pytest.fixture
def config():
    return RuntimeConfig(
        stage="silver",
        job_name="silver-test",
        bucket="ceiba-test-lakehouse",
        bucket_owner="123456789012",
        execution_id="a" * 32,
        control_table="silver-test-control",
        manifest_key="manifests/silver-input/test.json",
        manifest_version_id="version-01",
        manifest_sha256="b" * 64,
        artifact_revision="c" * 40,
    )


@pytest.fixture
def gold_options():
    return {
        "hmac_secret_id": "test/customer-hmac",
        "hmac_secret_version_id": "version-01",
        "timestamp_basis": "UTC",
        "warehouse_model_version": "1.0.0",
    }


def identity(config, **kwargs):
    return build_identity(
        config,
        expected_generation=0,
        expected_predecessor=None,
        **kwargs,
    )


def test_deterministic_fingerprint(config):
    first = identity(config)
    second = dict(reversed(list(first.items())))

    assert publication_fingerprint(first) == (publication_fingerprint(second))


def test_execution_id_does_not_change_identity(config):
    changed = replace(config, execution_id="d" * 32)

    assert identity(config) == identity(changed)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("manifest_version_id", "version-02"),
        ("manifest_sha256", "e" * 64),
        ("artifact_revision", "f" * 40),
        ("bucket_owner", "987654321098"),
        ("bucket", "another-test-bucket"),
        ("manifest_key", "manifests/silver-input/other.json"),
    ],
)
def test_source_change_changes_fingerprint(config, field, value):
    changed = replace(config, **{field: value})

    assert publication_fingerprint(identity(config)) != (
        publication_fingerprint(identity(changed))
    )


def test_predecessor_changes_fingerprint(config):
    previous = identity(config)

    current = build_identity(
        config,
        expected_generation=1,
        expected_predecessor="a" * 64,
    )

    assert publication_fingerprint(previous) != (publication_fingerprint(current))


@pytest.mark.parametrize("generation", [-1, True, "1", None])
def test_invalid_generation(config, generation):
    with pytest.raises(ValueError):
        build_identity(
            config,
            expected_generation=generation,
            expected_predecessor=None,
        )


def test_bootstrap_rejects_predecessor(config):
    with pytest.raises(ValueError):
        build_identity(
            config,
            expected_generation=0,
            expected_predecessor="a" * 64,
        )


def test_non_bootstrap_requires_predecessor(config):
    with pytest.raises(ValueError):
        build_identity(
            config,
            expected_generation=1,
            expected_predecessor=None,
        )


def test_reject_unversioned_manifest(config):
    with pytest.raises(ValueError):
        identity(replace(config, manifest_version_id="null"))


def test_reject_invalid_digest(config):
    with pytest.raises(ValueError):
        identity(replace(config, manifest_sha256="invalid"))


def test_silver_rejects_gold_options(config, gold_options):
    with pytest.raises(ValueError):
        identity(config, gold_options=gold_options)


def test_gold_requires_options(config):
    with pytest.raises(ValueError):
        identity(replace(config, stage="gold"))


@pytest.mark.parametrize(
    "field",
    [
        "hmac_secret_id",
        "hmac_secret_version_id",
        "timestamp_basis",
        "warehouse_model_version",
    ],
)
def test_gold_options_change_identity(config, gold_options, field):
    gold = replace(
        config,
        stage="gold",
        manifest_key="silver/runs/test/_published.json",
    )

    first = identity(gold, gold_options=gold_options)

    changed = {
        **gold_options,
        field: "different-value",
    }

    second = identity(gold, gold_options=changed)

    assert publication_fingerprint(first) != (publication_fingerprint(second))


def test_reject_unversioned_hmac(config, gold_options):
    gold = replace(config, stage="gold")

    with pytest.raises(ValueError):
        identity(
            gold,
            gold_options={
                **gold_options,
                "hmac_secret_version_id": "null",
            },
        )
