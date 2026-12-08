"""Local synthetic inputs and mocked AWS boundaries for D23.5.2."""

from copy import deepcopy
from io import BytesIO
from unittest.mock import Mock

import pytest

from orchestration import control, landing
from pipelines.ingestion.incremental_publication import Destination
from pipelines.ingestion.incremental_source import (
    IngestionError,
    canonical_json,
    digest,
    september_authorization,
)
from pipelines.silver.invoker import EMPTY_QUARANTINE
from scripts.september_workflow import release_approval, verify_receipt
from tests.integration.test_september_incremental import (
    BUCKET,
    OWNER,
    capture,
    write_september_sources,
)
from tests.unit.test_ingest_incremental import MemoryS3, MemoryTable, service_error

RUN = "a" * 32
REV = "b" * 40
NOW = 1000
LANDING_KEY = "artifacts/manifests/incremental/lote=03/_published.json"


def ref(key):
    return {
        "manifest_key": key,
        "manifest_version_id": "v1",
        "manifest_sha256": "a" * 64,
    }


class S3(MemoryS3):
    def add(self, key, body, *, version="v1"):
        self.objects[key] = (
            {
                "VersionId": version,
                "ContentLength": len(body),
                "ServerSideEncryption": "AES256",
            },
            body,
        )
        return {"key": key, "version_id": version, "sha256": digest(body)}

    def document(self, key, body):
        return self.add(key, canonical_json(body))

    def head_object(self, **kwargs):
        if kwargs["Key"] not in self.objects:
            raise service_error("AccessDenied", 403)
        return super().head_object(**kwargs)

    def list_objects_v2(self, *, Bucket, ExpectedBucketOwner, Prefix, MaxKeys):
        assert (Bucket, ExpectedBucketOwner, MaxKeys) == (BUCKET, OWNER, 1)
        return {
            "Contents": [
                {"Key": key} for key in sorted(self.objects) if key.startswith(Prefix)
            ][:1]
        }

    def get_object(self, *, Bucket, ExpectedBucketOwner, Key, VersionId=None):
        assert (Bucket, ExpectedBucketOwner) == (BUCKET, OWNER)
        meta, body = self.objects[Key]
        assert VersionId is None or VersionId == meta["VersionId"]
        return {**meta, "Body": BytesIO(body)}


def put_gate(s3, stage, fields):
    return s3.document(
        landing.gate_path(RUN, stage),
        {
            "execution": RUN,
            "stage": stage,
            "revision": REV,
            "expires_at": NOW + 200,
            **fields,
        },
    )


@pytest.fixture
def intake(tmp_path):
    batch = capture(write_september_sources(tmp_path))
    destination = Destination(BUCKET, OWNER)
    s3 = S3(destination)
    approved = {
        "candidate": september_authorization(batch.identity()),
        "versions": {source.name: "v1" for source in batch.files},
        "reception": RUN,
        "launch_bronze": True,
    }
    for source in batch.files:
        s3.add(f"reception/september/{RUN}/{source.name}", source.content)
    return s3, MemoryTable(batch_id=batch.batch_id), destination, approved


@pytest.mark.parametrize(
    "problem",
    [
        "batch",
        "inventory",
        "version",
        "size",
        "hash",
        "count",
        "header",
        "execution",
        "expired",
        "extra",
    ],
)
def test_intake_rejects_before_landing(intake, problem):
    s3, table, destination, approved = intake
    item = approved["candidate"]["files"][0]
    if problem == "batch":
        approved["candidate"]["batch_id"] = "lote_01"
    if problem == "inventory":
        approved["candidate"]["files"].pop()
    if problem == "version":
        approved["versions"][item["name"]] = "null"
    if problem == "size":
        item["size_bytes"] += 1
    if problem == "hash":
        item["sha256"] = "0" * 64
    if problem == "count":
        item["records"] += 1
    if problem == "header":
        key = f"reception/september/{RUN}/{item['name']}"
        content = b"INVALID\n"
        s3.add(key, content)
        item.update(size_bytes=len(content), sha256=digest(content))
    if problem == "expired":
        approved["expires_at"] = NOW
    request = {"authorization": put_gate(s3, "start", approved)}
    if problem == "extra":
        request["arguments"] = {"--bucket": "unknown"}
    with pytest.raises(ValueError):
        landing.ingest(
            s3,
            table,
            destination,
            REV,
            "c" * 32 if problem == "execution" else RUN,
            request,
            now=NOW,
        )
    assert table.history == [] and not s3.puts


def test_concurrent_intake_publishes_once(intake):
    s3, table, destination, approved = intake
    request = {"authorization": put_gate(s3, "start", approved)}

    def execute():
        return landing.ingest(s3, table, destination, REV, RUN, request, now=NOW)

    def win_first_claim(_item, _values):
        table.before_put = None
        execute()

    table.before_put = win_first_claim
    with pytest.raises(IngestionError, match="CLAIM_RACED"):
        execute()

    assert sum(s3.puts.values()) == 8
    assert s3.puts[LANDING_KEY] == 1
    assert sum(item["status"] == "PUBLISHED" for item in table.history) == 1
    execute()
    assert sum(s3.puts.values()) == 8


@pytest.fixture
def settings():
    result = {
        "bucket": BUCKET,
        "owner": OWNER,
        "revision": REV,
        "previous_sources": {
            "historical": ref("bronze/manifests/historical/example.json"),
            **{
                number: ref(
                    f"bronze/incremental/lote={number}/runs/{RUN}/_published.json"
                )
                for number in ("01", "02")
            },
        },
    }
    for stage in ("bronze", "silver", "gold"):
        result[stage] = {
            "job": f"synthetic-{stage}",
            "table": f"{stage}-control",
            "revision": REV,
            "execution": RUN,
            "timeout": 30,
            "predecessor": "c" * 64,
            "script": f"s3://{BUCKET}/{stage}.py",
            "zip": f"s3://{BUCKET}/{stage}.zip",
            "protected": {"bucket": BUCKET},
        }
    result["silver"]["protected"]["bronze_control_table"] = "bronze-control"
    result["gold"]["protected"].update(
        silver_control_table="silver-control",
        timestamp_basis="utc",
        hmac_secret_id="synthetic-hmac-id",
        hmac_secret_version_id="synthetic-hmac-version",
        warehouse_secret_id="synthetic-dw-id",
        warehouse_secret_version_id="synthetic-dw-version",
        **{"customer-driver-env-vars": "CUSTOMER_CEIBA_SEPTEMBER_WORKFLOW=1"},
    )
    return result


def test_september_workflow_and_catalog_recovery(intake, settings, monkeypatch):
    s3, table, destination, approved = intake
    request = {"authorization": put_gate(s3, "start", approved)}
    context = landing.ingest(s3, table, destination, REV, RUN, request, now=NOW)
    assert table.item["status"] == "PUBLISHED" and sum(s3.puts.values()) == 8
    assert landing.ingest(s3, table, destination, REV, RUN, request, now=NOW) == context
    assert sum(s3.puts.values()) == 8
    assert context["landing"]["manifest_key"] == LANDING_KEY

    glue, bronze_table = Mock(), Mock()
    verifier = control.Verifier(
        s3, glue, Mock(), bronze_table, settings, clock=lambda: NOW
    )

    def get_job(JobName):
        spec = settings[JobName.removeprefix("synthetic-")]
        return {
            "Job": {
                "Command": {"ScriptLocation": spec["script"]},
                "Timeout": spec["timeout"],
                "MaxRetries": 0,
                "ExecutionProperty": {"MaxConcurrentRuns": 1},
                "NonOverridableArguments": {
                    "--extra-py-files": spec["zip"],
                    **{f"--{k}": v for k, v in spec["protected"].items()},
                },
            }
        }

    glue.get_job.side_effect = get_job
    bronze_table.get_item.return_value = {}
    plan = verifier.prepare("bronze", RUN, context)
    assert set(plan["arguments"]) == {
        "--batch-id",
        "--manifest-key",
        "--manifest-version-id",
        "--manifest-sha256",
        "--september-approval-sha256",
    }
    assert plan["arguments"]["--batch-id"] == "lote_03"
    with pytest.raises(ValueError, match="without a committed publication"):
        verifier.verify("bronze", context)

    bronze_ref = ref(f"bronze/incremental/lote=03/runs/{RUN}/_published.json")
    bronze_table.get_item.return_value = {
        "Item": {
            **bronze_ref,
            "status": "PUBLISHED",
            "batch_sha256": context["batch_sha256"],
            **{f"landing_{k}": v for k, v in context["landing"].items()},
        }
    }
    check_bronze = Mock(side_effect=ValueError("Incomplete Bronze publication"))
    monkeypatch.setattr(control, "read_bronze_publication", check_bronze)
    with pytest.raises(ValueError, match="Incomplete Bronze"):
        verifier.verify("bronze", context)
    check_bronze.side_effect = None
    check_bronze.return_value = {"manifest": {"total_rows": 17}}
    context["bronze"] = {"value": verifier.verify("bronze", context)}
    assert verifier.prepare("silver", RUN, context) == {"status": "waiting"}
    settings["quarantine"] = s3.document(
        "manifests/authorizations/empty.json", EMPTY_QUARANTINE
    )
    input_body = canonical_json(control.silver_input(settings, context))
    source = s3.add(f"manifests/silver-input/{digest(input_body)}.json", input_body)
    silver_input = {f"manifest_{k}": v for k, v in source.items()}
    current = {
        f"{stage}-control": {"generation": 1, "fingerprint": spec["predecessor"]}
        for stage, spec in settings.items()
        if stage in {"silver", "gold"}
    }
    monkeypatch.setattr(
        control, "read_current", lambda store: (current[store.table_name], {})
    )

    expected = {}
    for stage in ("silver", "gold"):
        source = silver_input if stage == "silver" else expected["silver"]["reference"]
        doc = release_approval(settings, stage, source, NOW + 60)
        decision = s3.document(f"manifests/{stage}-approvals/{REV}/{RUN}.json", doc)
        put_gate(
            s3,
            stage,
            {
                "launch": True,
                "approval": {k: decision[k] for k in ("version_id", "sha256")},
                **({"input": source} if stage == "silver" else {}),
            },
        )
        before = deepcopy(current[f"{stage}-control"])
        current[f"{stage}-control"]["generation"] = 3
        with pytest.raises(ValueError, match="generation"):
            verifier.prepare(stage, RUN, context)
        current[f"{stage}-control"] = before
        prepared = verifier.prepare(stage, RUN, context)
        assert prepared["status"] == "ready"
        assert set(prepared["arguments"]) == {
            "--execution_id",
            "--input_manifest_key",
            "--input_manifest_version_id",
            "--input_manifest_sha256",
            "--approval_version_id",
            "--approval_sha256",
        }
        assert not any("secret" in item for item in prepared["arguments"])
        context[stage] = {"value": prepared}
        output_ref = ref(f"{stage}/runs/execution_id={RUN}/_published.json")
        current[f"{stage}-control"] = {
            "generation": 2,
            "fingerprint": prepared["fingerprint"],
            "output_manifest": output_ref,
        }
        if stage == "silver":
            monkeypatch.setattr(
                control, "read_silver", lambda *_: (None, {"tables": []})
            )
        else:
            gold_body = {
                "schema_version": control.PHYSICAL_VERSION,
                "silver_reference": expected["silver"]["reference"],
                "silver_fingerprint": expected["silver"]["fingerprint"],
                "silver_generation": 2,
            }
            monkeypatch.setattr(
                control, "read_gold", Mock(return_value=(None, gold_body))
            )
            monkeypatch.setattr(control, "verify_physical", Mock())
        expected[stage] = verifier.verify(stage, context)
        context[stage] = {"value": expected[stage]}
        assert verifier.prepare(stage, RUN, context) == expected[stage]

    assert verifier.final(RUN, context) == {"status": "waiting"}
    rows = {"fact_factura": 3}
    put_gate(
        s3,
        "final",
        {
            "silver": expected["silver"]["reference"],
            "gold": expected["gold"]["reference"],
            "receipt": {
                key: expected["gold"][key]
                for key in ("generation", "fingerprint", "reference")
            },
            "reconciled": rows,
        },
    )
    catalog = {"rows": rows, "database": "ceiba_analitica_mock", "references": {}}
    monkeypatch.setattr(control, "build_plan", lambda *_: catalog)
    seals = Mock(side_effect=[ValueError("Missing seal"), None])
    monkeypatch.setattr(control, "verify_seals", seals)
    check_catalog = Mock()
    monkeypatch.setattr(control, "verify_catalog", check_catalog)
    with pytest.raises(ValueError, match="Missing seal"):
        verifier.final(RUN, context)
    check_catalog.assert_not_called()
    assert verifier.final(RUN, context)["status"] == "complete"
    check_catalog.assert_called_once()


def test_gold_receipt_attestation(monkeypatch):
    current = {"generation": 2, "output_manifest": ref("gold/example.json")}
    body = {
        "silver_generation": 2,
        "row_counts": {"fact_factura": 1},
        "execution_id": RUN,
        "fingerprint": "c" * 64,
    }
    cursor = Mock()
    cursor.fetchone.side_effect = [("ceiba_dw", "on"), (body["row_counts"],)]
    connection = Mock()
    from contextlib import nullcontext

    connection.cursor.return_value = nullcontext(cursor)
    monkeypatch.setattr("pipelines.gold.execution.read_pointer", lambda _: "pointer")
    check = Mock()
    monkeypatch.setattr("scripts.september_workflow.check_pointer", check)
    assert (
        verify_receipt(connection, current, body)["reference"]
        == current["output_manifest"]
    )
    check.assert_called_once_with("pointer", current, body)
