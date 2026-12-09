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


class _TrackedStream:
    """Simula StreamingBody registrando cierres y leyendo trozos pequeños."""

    def __init__(self, data: bytes, max_chunk: int | None = None) -> None:
        self._data = data
        self._pos = 0
        self._max_chunk = max_chunk
        self.closed = False

    def read(self, amt: int = -1) -> bytes:
        if self._pos >= len(self._data):
            return b""
        if amt is None or amt < 0:
            amt = len(self._data) - self._pos
        if self._max_chunk is not None:
            amt = min(amt, self._max_chunk)
        end = min(len(self._data), self._pos + amt)
        chunk = self._data[self._pos : end]
        self._pos = end
        return chunk

    def close(self) -> None:
        self.closed = True


@pytest.mark.parametrize(
    "problem",
    [
        "truncated",
        "overflow",
        "sha256_mismatch",
        "bad_utf8",
        "bad_shape",
        "bad_conversion",
        "bom_unexpected",
        "bom_missing",
    ],
)
def test_streaming_validation_rejects_and_closes_streams(intake, problem):
    s3, table, destination, approved = intake
    opened_streams = []
    target_name = "NOVEDADES_CAJAS_SEP2026.csv"
    target_key = f"reception/september/{RUN}/{target_name}"
    meta, body = s3.objects[target_key]

    if problem == "bom_unexpected":
        body = b"\xef\xbb\xbf" + body
    elif problem == "bom_missing":
        approved["candidate"]["regional_profile"]["encoding"] = "UTF-8-SIG"
        for entry in approved["candidate"]["files"]:
            entry["encoding"] = "UTF-8-SIG"
            k = f"reception/september/{RUN}/{entry['name']}"
            if entry["name"] == "NOVEDADES_CAJAS_SEP2026.csv":
                continue
            m, b = s3.objects[k]
            utf8_body = b"\xef\xbb\xbf" + b.decode("CP1252").encode("utf-8")
            s3.add(k, utf8_body)
            entry.update(size_bytes=len(utf8_body), sha256=digest(utf8_body))
    elif problem == "bad_utf8":
        approved["candidate"]["regional_profile"]["encoding"] = "UTF-8"
        for entry in approved["candidate"]["files"]:
            entry["encoding"] = "UTF-8"
        body = body + b"\xff"
    elif problem == "bad_shape":
        body = body + b"00025;3;POS\n"
    elif problem == "bad_conversion":
        body = body.replace(b";2;", b";NO_INT;")

    if problem not in {"truncated", "overflow", "sha256_mismatch"}:
        s3.add(target_key, body)
        for entry in approved["candidate"]["files"]:
            if entry["name"] == target_name:
                entry.update(size_bytes=len(body), sha256=digest(body))

    orig_get = s3.get_object

    def tracked_get_object(**kwargs):
        resp = orig_get(**kwargs)
        if not kwargs["Key"].startswith("reception/september/"):
            return resp
        raw_bytes = resp["Body"].read()
        if kwargs["Key"] == target_key:
            if problem == "truncated":
                raw_bytes = raw_bytes[:-1]
            elif problem == "overflow":
                raw_bytes = raw_bytes + b"X"
            elif problem == "sha256_mismatch":
                raw_bytes = raw_bytes[:-1] + (b"X" if raw_bytes[-1:] != b"X" else b"Y")
        stream = _TrackedStream(raw_bytes, max_chunk=2)
        opened_streams.append(stream)
        return {**resp, "Body": stream}

    s3.get_object = tracked_get_object
    request = {"authorization": put_gate(s3, "start", approved)}

    with pytest.raises(ValueError):
        landing.ingest(s3, table, destination, REV, RUN, request, now=NOW)

    assert opened_streams and all(stream.closed for stream in opened_streams)
    assert table.history == [] and not s3.puts


def test_fragmented_bom_utf8_sig_succeeds_and_closes_streams(tmp_path):
    batch = capture(write_september_sources(tmp_path))
    destination = Destination(BUCKET, OWNER)
    s3 = S3(destination)
    profile = {**batch.regional_profile, "encoding": "UTF-8-SIG"}
    files_meta = []
    for source in batch.files:
        raw_sig = b"\xef\xbb\xbf" + source.content.decode("CP1252").encode("utf-8")
        s3.add(f"reception/september/{RUN}/{source.name}", raw_sig)
        files_meta.append(
            {
                "name": source.name,
                "format": "csv",
                "encoding": "UTF-8-SIG",
                "size_bytes": len(raw_sig),
                "records": source.records,
                "sha256": digest(raw_sig),
            }
        )
    identity = {
        "batch_id": batch.batch_id,
        "source_period": batch.source_period,
        "contract_version": batch.contract_version,
        "contract_sha256": batch.contract_sha256,
        "files": files_meta,
        "regional_profile": profile,
    }
    approved = {
        "candidate": september_authorization(identity),
        "versions": {source.name: "v1" for source in batch.files},
        "reception": RUN,
        "launch_bronze": True,
    }
    opened_streams = []
    orig_get = s3.get_object

    def tracked_get_object(**kwargs):
        resp = orig_get(**kwargs)
        if not kwargs["Key"].startswith("reception/september/"):
            return resp
        stream = _TrackedStream(resp["Body"].read(), max_chunk=1)
        opened_streams.append(stream)
        return {**resp, "Body": stream}

    s3.get_object = tracked_get_object
    request = {"authorization": put_gate(s3, "start", approved)}
    table = MemoryTable(batch_id=batch.batch_id)
    result = landing.ingest(s3, table, destination, REV, RUN, request, now=NOW)

    assert result["batch_sha256"] == digest(canonical_json(identity))
    assert opened_streams and all(stream.closed for stream in opened_streams)


def test_deferred_readers_capture_no_buffers_or_closures():
    import gc

    reader = landing._SourceReader(
        s3=object(),
        bucket=BUCKET,
        owner=OWNER,
        key="reception/september/x/a.csv",
        version_id="v1",
        sha256="a" * 64,
        size_bytes=123,
    )
    assert getattr(reader.__call__, "__closure__", None) is None
    assert not any(
        isinstance(ref_obj, (bytes, bytearray)) for ref_obj in gc.get_referents(reader)
    )


def test_partial_failure_recovery_skips_redownload_of_published_files(
    intake, monkeypatch
):
    from pipelines.ingestion import incremental_publication as pub

    monkeypatch.setattr(pub.time, "sleep", lambda _: None)
    s3, table, destination, approved = intake
    request = {"authorization": put_gate(s3, "start", approved)}

    reception_reads = []
    orig_get = s3.get_object

    def counting_get(**kwargs):
        if kwargs["Key"].startswith("reception/september/"):
            reception_reads.append(kwargs["Key"].rsplit("/", 1)[-1])
        return orig_get(**kwargs)

    s3.get_object = counting_get
    sorted_names = sorted(landing.FILES)
    s3.failed_key = f"landing/incremental/lote=03/{sorted_names[3]}"

    with pytest.raises(IngestionError, match="S3_RETRY_EXHAUSTED"):
        landing.ingest(s3, table, destination, REV, RUN, request, now=NOW)

    assert table.item["status"] == "FAILED_RETRYABLE"
    published = sum(
        s3.puts[f"landing/incremental/lote=03/{n}"] for n in sorted_names[:3]
    )
    assert published == 3

    reception_reads.clear()
    s3.failed_key = None
    result = landing.ingest(s3, table, destination, REV, RUN, request, now=NOW)

    assert table.item["status"] == "PUBLISHED"
    assert result["landing"]["manifest_key"] == LANDING_KEY
    # Fase 1 lee los 7 archivos (1 vez c/u), pero Fase 2 solo descarga 4..7.
    for published_name in sorted_names[:3]:
        assert reception_reads.count(published_name) == 1
    for remaining_name in sorted_names[3:]:
        assert reception_reads.count(remaining_name) == 2


def test_lease_expiration_during_second_read_aborts_before_put(intake, monkeypatch):
    from pipelines.ingestion import incremental_publication as pub

    clock = [NOW]
    monkeypatch.setattr(pub, "now_epoch", lambda: clock[0])
    s3, table, destination, approved = intake
    request = {"authorization": put_gate(s3, "start", approved)}

    orig_get = s3.get_object
    phase = {"reads": 0}

    def expiring_get(**kwargs):
        if kwargs["Key"].startswith("reception/september/"):
            phase["reads"] += 1
            # En lectura #8 (Fase 2), avanzar reloj más allá del lease (120s).
            if phase["reads"] == 8:
                clock[0] += pub.LEASE_SECONDS + 1
        return orig_get(**kwargs)

    s3.get_object = expiring_get
    with pytest.raises(IngestionError, match="LEASE_LOST"):
        landing.ingest(s3, table, destination, REV, RUN, request, now=NOW)

    assert not s3.puts
    assert table.item["status"] == "IN_PROGRESS"


def test_integrity_error_on_second_read_marks_reservation_retryable(intake):
    s3, table, destination, approved = intake
    request = {"authorization": put_gate(s3, "start", approved)}
    source_key = f"reception/september/{RUN}/{sorted(landing.FILES)[0]}"
    original_get = s3.get_object
    reads = 0

    def corrupt_second_read(**kwargs):
        nonlocal reads
        response = original_get(**kwargs)
        if kwargs["Key"] == source_key:
            reads += 1
            if reads == 2:
                response["Body"] = BytesIO(response["Body"].read() + b"corrupt")
        return response

    s3.get_object = corrupt_second_read
    with pytest.raises(ValueError, match="Incomplete S3 object content"):
        landing.ingest(s3, table, destination, REV, RUN, request, now=NOW)

    assert table.item["status"] == "FAILED_RETRYABLE"
    assert table.item["owner_token"]
    assert not s3.puts


@pytest.mark.parametrize("fence_field", ["owner_token", "attempt"])
def test_integrity_error_does_not_update_reclaimed_reservation(intake, fence_field):
    s3, table, destination, approved = intake
    request = {"authorization": put_gate(s3, "start", approved)}
    source_key = f"reception/september/{RUN}/{sorted(landing.FILES)[0]}"
    original_get = s3.get_object
    reads = 0
    original_reservation = {}

    def reclaim_before_second_read(**kwargs):
        nonlocal reads
        response = original_get(**kwargs)
        if kwargs["Key"] == source_key:
            reads += 1
            if reads == 2:
                original_reservation.update(table.item)
                table.item = {
                    **table.item,
                    "owner_token": "new-owner",
                    "attempt": table.item["attempt"] + 1,
                }
                response["Body"] = BytesIO(response["Body"].read() + b"corrupt")
        return response

    s3.get_object = reclaim_before_second_read
    with pytest.raises(ValueError, match="Incomplete S3 object content"):
        landing.ingest(s3, table, destination, REV, RUN, request, now=NOW)

    assert original_reservation[fence_field] != table.item[fence_field]
    assert table.item["status"] == "IN_PROGRESS"
    assert table.item["owner_token"] == "new-owner"


def test_manifest_and_hashes_match_eager_publication(tmp_path, monkeypatch):
    from pipelines.ingestion import incremental_publication as pub

    monkeypatch.setattr(pub, "now_epoch", lambda: NOW)
    batch = capture(write_september_sources(tmp_path))
    destination = Destination(BUCKET, OWNER)
    eager_s3 = S3(destination)
    eager_table = MemoryTable(batch_id=batch.batch_id)
    approval_doc = september_authorization(batch.identity())
    approval_sha = digest(canonical_json(approval_doc))
    eager_res = pub.publish(
        batch,
        destination,
        eager_s3,
        eager_table,
        approval_sha256=approval_sha,
        scoped_lookup=True,
    )

    stream_s3 = S3(destination)
    stream_table = MemoryTable(batch_id=batch.batch_id)
    for source in batch.files:
        stream_s3.add(f"reception/september/{RUN}/{source.name}", source.content)
    approved = {
        "candidate": approval_doc,
        "versions": {source.name: "v1" for source in batch.files},
        "reception": RUN,
        "launch_bronze": True,
    }
    request = {"authorization": put_gate(stream_s3, "start", approved)}
    # Alinear VersionId asignados en landing/ para comparar el manifiesto byte a byte.
    next_id = [0]
    orig_put = stream_s3.put_object

    def aligned_put(**kwargs):
        orig_put(**kwargs)
        next_id[0] += 1
        version = f"v{next_id[0]}"
        meta, body = stream_s3.objects[kwargs["Key"]]
        meta["VersionId"] = version
        return {"VersionId": version}

    stream_s3.put_object = aligned_put
    stream_res = landing.ingest(
        stream_s3, stream_table, destination, REV, RUN, request, now=NOW
    )

    assert stream_res["batch_sha256"] == eager_res["batch_sha256"]
    assert stream_res["authorization_sha256"] == approval_sha
    assert stream_res["landing"]["manifest_key"] == eager_res["manifest_key"]
    assert stream_res["landing"]["manifest_sha256"] == eager_res["manifest_sha256"]
    assert stream_s3.objects[LANDING_KEY][1] == eager_s3.objects[LANDING_KEY][1]
