"""Offline negative approval coverage for D23.5.3.B.5-J.1."""

from copy import deepcopy
from unittest.mock import Mock

import pytest

from orchestration import control
from pipelines.ingestion.incremental_publication import Destination
from pipelines.ingestion.incremental_source import canonical_json, digest
from pipelines.silver.invoker import EMPTY_QUARANTINE
from scripts.september_workflow import release_approval
from tests.unit.test_september_workflow import (
    BUCKET,
    NOW,
    OWNER,
    REV,
    RUN,
    S3,
    put_gate,
    ref,
)
from tests.unit.test_september_workflow import settings as settings_fixture

settings = settings_fixture


@pytest.fixture
def workflow(settings, monkeypatch):
    s3 = S3(Destination(BUCKET, OWNER))
    glue = Mock()
    ddb = Mock()
    bronze = Mock()

    verifier = control.Verifier(
        s3,
        glue,
        ddb,
        bronze,
        settings,
        clock=lambda: NOW,
    )

    settings["quarantine"] = s3.document(
        "manifests/authorizations/empty.json",
        EMPTY_QUARANTINE,
    )

    context = {
        "authorization_sha256": "d" * 64,
        "bronze": {
            "value": {
                "status": "committed",
                "reference": ref(
                    f"bronze/incremental/lote=03/runs/{RUN}/_published.json"
                ),
                "rows": 17,
            }
        },
        "silver": {
            "value": {
                "status": "committed",
                "reference": ref(f"silver/runs/execution_id={RUN}/_published.json"),
                "generation": 2,
                "fingerprint": "e" * 64,
            }
        },
    }

    body = canonical_json(control.silver_input(settings, context))

    source = s3.add(
        f"manifests/silver-input/{digest(body)}.json",
        body,
    )

    sources = {
        "silver": {f"manifest_{key}": value for key, value in source.items()},
        "gold": context["silver"]["value"]["reference"],
    }

    current = {
        settings[stage]["table"]: {
            "generation": 1,
            "fingerprint": settings[stage]["predecessor"],
        }
        for stage in ("silver", "gold")
    }

    monkeypatch.setattr(
        control,
        "read_current",
        lambda store: (current[store.table_name], {}),
    )

    def get_job(JobName):
        stage = JobName.removeprefix("synthetic-")
        spec = settings[stage]

        return {
            "Job": {
                "Command": {
                    "ScriptLocation": spec["script"],
                },
                "Timeout": spec["timeout"],
                "MaxRetries": 0,
                "ExecutionProperty": {
                    "MaxConcurrentRuns": 1,
                },
                "NonOverridableArguments": {
                    "--extra-py-files": spec["zip"],
                    **{f"--{key}": value for key, value in spec["protected"].items()},
                },
            }
        }

    glue.get_job.side_effect = get_job

    return verifier, s3, settings, context, sources, current


def approve(workflow, stage, *, launch=True, source=None):
    _, s3, settings, _, sources, _ = workflow

    if source is None:
        source = sources[stage]

    document = release_approval(settings, stage, source, NOW + 60)

    decision = s3.document(
        f"manifests/{stage}-approvals/{REV}/{RUN}.json",
        document,
    )

    fields = {
        "launch": launch,
        "approval": {key: decision[key] for key in ("version_id", "sha256")},
    }

    if stage == "silver":
        fields["input"] = sources["silver"]

    put_gate(s3, stage, fields)

    return fields


def assert_no_side_effects(workflow):
    verifier, s3, _, _, _, _ = workflow

    assert not s3.puts
    verifier.glue.start_job_run.assert_not_called()
    verifier.glue.get_job.assert_not_called()

    for store in verifier.stores.values():
        assert store is not None


def test_silver_rejects_wrong_approval_sha256(workflow):
    verifier, s3, _, context, _, _ = workflow

    fields = approve(workflow, "silver")
    assert verifier.prepare("silver", RUN, context)["status"] == "ready"

    verifier.glue.reset_mock()

    fields["approval"]["sha256"] = "0" * 64
    put_gate(s3, "silver", fields)

    with pytest.raises(ValueError, match="Manifest SHA-256 mismatch"):
        verifier.prepare("silver", RUN, context)

    assert_no_side_effects(workflow)


@pytest.mark.parametrize("stage", ["silver", "gold"])
def test_rejects_wrong_current_predecessor(workflow, stage):
    verifier, _, settings, context, _, current = workflow

    approve(workflow, stage)

    assert verifier.prepare(stage, RUN, context)["status"] == "ready"

    verifier.glue.reset_mock()

    current[settings[stage]["table"]]["fingerprint"] = "f" * 64

    with pytest.raises(
        ValueError,
        match="Unexpected publication generation or fingerprint",
    ):
        verifier.prepare(stage, RUN, context)

    assert_no_side_effects(workflow)


@pytest.mark.parametrize(
    ("field", "wrong_value"),
    [
        ("manifest_key", "silver/wrong/_published.json"),
        ("manifest_version_id", "wrong-version"),
        ("manifest_sha256", "f" * 64),
    ],
)
def test_gold_rejects_approval_for_wrong_silver(workflow, field, wrong_value):
    verifier, _, _, context, sources, _ = workflow

    approve(workflow, "gold")

    assert verifier.prepare("gold", RUN, context)["status"] == "ready"

    verifier.glue.reset_mock()

    wrong_source = deepcopy(sources["gold"])
    wrong_source[field] = wrong_value

    approve(workflow, "gold", source=wrong_source)

    with pytest.raises(
        ValueError,
        match="Gold release approval does not match job arguments",
    ):
        verifier.prepare("gold", RUN, context)

    assert_no_side_effects(workflow)


@pytest.mark.parametrize("stage", ["silver", "gold"])
def test_launch_false_keeps_workflow_waiting(workflow, stage):
    verifier, _, _, context, _, _ = workflow

    approve(workflow, stage, launch=False)

    assert verifier.prepare(stage, RUN, context) == {"status": "waiting"}

    assert_no_side_effects(workflow)


@pytest.mark.parametrize("stage", ["silver", "gold"])
def test_rejects_wrong_approved_predecessor(workflow, stage):
    verifier, s3, settings, context, sources, _ = workflow

    fields = approve(workflow, stage)

    document = release_approval(settings, stage, sources[stage], NOW + 60)

    document["identity"]["expected_predecessor"] = "f" * 64

    decision = s3.document(
        f"manifests/{stage}-approvals/{REV}/{RUN}.json",
        document,
    )

    fields["approval"] = {key: decision[key] for key in ("version_id", "sha256")}

    put_gate(s3, stage, fields)

    with pytest.raises(
        ValueError,
        match="Approval does not authorize this differential generation",
    ):
        verifier.prepare(stage, RUN, context)

    assert_no_side_effects(workflow)
