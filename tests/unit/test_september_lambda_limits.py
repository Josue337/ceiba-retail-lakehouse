import base64
import gzip
import hashlib
import http.server
import json
import os
import resource
import subprocess
import sys
import threading
import tracemalloc

from orchestration import landing
from orchestration.control import handler, workflow_config
from pipelines.ingestion.incremental_publication import Destination
from pipelines.ingestion.incremental_source import (
    BRONZE_SCHEMA,
    canonical_json,
    digest,
    september_authorization,
    september_effective_contract,
)
from pipelines.ingestion.september_contract import (
    MAX_SOURCE_BYTES,
    SEPTEMBER,
    SEPTEMBER_CONTRACT,
    SEPTEMBER_VERSION,
)
from pipelines.ingestion.upload_landing import checksum_base64
from tests.integration.test_september_incremental import BUCKET, OWNER, PROFILE
from tests.unit.test_ingest_incremental import MemoryTable


def test_control_workflow_configuration_round_trips_compressed():
    settings = {
        "revision": "a" * 40,
        "prior_sources": {
            name: {
                "manifest_key": f"bronze/{name}/_published.json",
                "manifest_version_id": f"version-{name}",
                "manifest_sha256": "b" * 64,
            }
            for name in ("historical", "01", "02")
        },
        "quarantine": {
            "key": "manifests/authorizations/empty.json",
            "version_id": "quarantine-version",
            "sha256": "c" * 64,
        },
        "silver": {"predecessor": "d" * 64},
        "gold": {"predecessor": "e" * 64},
    }
    compressed = base64.b64encode(
        gzip.compress(json.dumps(settings, separators=(",", ":")).encode(), mtime=0)
    ).decode()
    environment = {"WORKFLOW": compressed}
    serialized_bytes = len(json.dumps(environment, separators=(",", ":")).encode())

    decoded = workflow_config(environment["WORKFLOW"])

    assert decoded == settings
    assert serialized_bytes < 3500
    assert callable(handler)


def test_landing_contract_maximum_exceeds_lambda_memory_limit():
    lambda_memory_limit = 3008 * 1024 * 1024
    maximum_retained_source_bytes = len(SEPTEMBER_CONTRACT["files"]) * MAX_SOURCE_BYTES

    assert len(SEPTEMBER_CONTRACT["files"]) == 7
    assert maximum_retained_source_bytes == 3_758_096_384
    assert maximum_retained_source_bytes > lambda_memory_limit


class _RepeatingCsvStream:
    """Genera filas CSV válidas bajo demanda sin retener el archivo completo."""

    def __init__(self, header_bytes: bytes, row_bytes: bytes, repetitions: int) -> None:
        self._header = header_bytes
        self._row = row_bytes
        self._total = len(header_bytes) + len(row_bytes) * repetitions
        self._pos = 0
        self.closed = False

    def read(self, amt: int = -1) -> bytes:
        if self._pos >= self._total:
            return b""
        if amt is None or amt < 0:
            amt = self._total - self._pos
        if self._pos < len(self._header):
            take = min(amt, len(self._header) - self._pos)
            chunk = self._header[self._pos : self._pos + take]
            self._pos += take
            return chunk
        rel = (self._pos - len(self._header)) % len(self._row)
        take = min(amt, len(self._row) - rel, self._total - self._pos)
        chunk = self._row[rel : rel + take]
        self._pos += take
        return chunk

    def close(self) -> None:
        self.closed = True


def _sample_rows_for_september():
    pad = "X" * 400
    return {
        "CLIENTES_SEP2026.csv": (
            f"CC;00000099;{pad};;NULL;;00008;02/12/1990;;05001;SÍ;"
            "2026-09-01T09:00:00-04:00;2026-09-01T10:01:00\n"
        ),
        "DETALLE_SEP2026.csv": (
            f"00025;0007;1;1;{pad};1,000;1.000,00;10,00;190,00;1.180,00\n"
        ),
        "NOVEDADES_CAJAS_SEP2026.csv": f"00025;2;POS;{pad};NO\n",
        "NOVEDADES_HORARIOS_SEP2026.csv": "00025;2;01/09/2026;22:00;02:00;NO;\n",
        "NOVEDADES_TIENDAS_SEP2026.csv": (
            f"00025;{pad};MIN;001;05001;Sintética;;4,650000;-74,050000;"
            "120,50;ACTIVA;01/09/2026;;3001234;2026-09-01T08:00:00Z\n"
        ),
        "PAGOS_SEP2026.csv": f"00025;0007;1;1;EFECTIVO;1.180,00;;;{pad}\n",
        "VENTAS_SEP2026.csv": (
            f"00025;0007;1;{pad};01/09/2026;23:10:00;2;WEB;CC;00000099;"
            "1.000,00;10,00;190,00;1.180,00;E;2026-09-03T03:30:00Z\n"
        ),
    }


def _describe_synthetic_stream(header_bytes: bytes, row_bytes: bytes, min_bytes: int):
    repetitions = max(
        1, (min_bytes - len(header_bytes) + len(row_bytes) - 1) // len(row_bytes)
    )
    hasher = hashlib.sha256()
    hasher.update(header_bytes)
    for _ in range(repetitions):
        hasher.update(row_bytes)
    size_bytes = len(header_bytes) + len(row_bytes) * repetitions
    return size_bytes, repetitions, hasher.hexdigest()


class _StreamingMemoryS3:
    """Mock S3 sin retención de los 7 archivos para medir memoria real de Landing."""

    def __init__(self, gate_key: str, gate_body: bytes, specs: dict) -> None:
        self.gate_key = gate_key
        self.gate_body = gate_body
        self.specs = specs
        self.published = {}

    def get_bucket_versioning(self, **kwargs):
        assert kwargs == {"Bucket": BUCKET, "ExpectedBucketOwner": OWNER}
        return {"Status": "Enabled"}

    def head_object(self, *, Bucket, ExpectedBucketOwner, Key, ChecksumMode):
        assert (Bucket, ExpectedBucketOwner, ChecksumMode) == (BUCKET, OWNER, "ENABLED")
        if Key not in self.published:
            from tests.unit.test_ingest_incremental import service_error

            raise service_error("404", 404)
        return self.published[Key].copy()

    def get_object(self, *, Bucket, ExpectedBucketOwner, Key, VersionId=None):
        assert (Bucket, ExpectedBucketOwner) == (BUCKET, OWNER)
        if Key == self.gate_key:
            assert VersionId == "gate-v1"
            return {
                "VersionId": "gate-v1",
                "ContentLength": len(self.gate_body),
                "ServerSideEncryption": "AES256",
                "Body": _RepeatingCsvStream(self.gate_body, b"", 0),
            }
        name = Key.rsplit("/", 1)[-1]
        header_bytes, row_bytes, repetitions, size_bytes = self.specs[name]
        assert VersionId == "v1"
        return {
            "VersionId": "v1",
            "ContentLength": size_bytes,
            "ServerSideEncryption": "AES256",
            "Body": _RepeatingCsvStream(header_bytes, row_bytes, repetitions),
        }

    def put_object(self, *, Bucket, ExpectedBucketOwner, Key, Body, **args):
        assert (Bucket, ExpectedBucketOwner) == (BUCKET, OWNER)
        assert args["IfNoneMatch"] == "*"
        assert args["ContentLength"] == len(Body)
        assert args["ChecksumSHA256"] == checksum_base64(digest(Body))
        assert Key not in self.published
        version = f"v{len(self.published) + 1}"
        # Retener únicamente metadatos para no distorsionar la medición de Landing.
        self.published[Key] = {
            "VersionId": version,
            "ContentLength": len(Body),
            "ChecksumSHA256": args["ChecksumSHA256"],
            "ServerSideEncryption": args["ServerSideEncryption"],
        }
        return {"VersionId": version}


def test_landing_streaming_bounds_memory_and_tmp_across_seven_files(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    encoding = PROFILE["encoding"]
    sample_rows = _sample_rows_for_september()
    specs = {}
    file_entries = []
    for name in sorted(SEPTEMBER_CONTRACT["files"]):
        target_bytes = (
            256 * 1024 if name == "NOVEDADES_HORARIOS_SEP2026.csv" else 4 * 1024 * 1024
        )
        headers = SEPTEMBER_CONTRACT["files"][name]["headers"]
        header_bytes = (SEPTEMBER_CONTRACT["delimiter"].join(headers) + "\n").encode(
            encoding
        )
        row_bytes = sample_rows[name].encode(encoding)
        size_bytes, records, sha256 = _describe_synthetic_stream(
            header_bytes, row_bytes, target_bytes
        )
        specs[name] = (header_bytes, row_bytes, records, size_bytes)
        file_entries.append(
            {
                "name": name,
                "format": "csv",
                "encoding": encoding,
                "size_bytes": size_bytes,
                "records": records,
                "sha256": sha256,
            }
        )

    total_batch_bytes = sum(entry["size_bytes"] for entry in file_entries)
    max_file_bytes = max(entry["size_bytes"] for entry in file_entries)
    assert total_batch_bytes > 24 * 1024 * 1024

    schema = json.loads(BRONZE_SCHEMA.read_bytes())
    contract_hash = digest(canonical_json(september_effective_contract(schema)))
    identity = {
        "batch_id": SEPTEMBER,
        "source_period": SEPTEMBER_CONTRACT["source_period"],
        "contract_version": SEPTEMBER_VERSION,
        "contract_sha256": contract_hash,
        "files": file_entries,
        "regional_profile": PROFILE,
    }
    run_id = "a" * 32
    gate_doc = canonical_json(
        {
            "execution": run_id,
            "revision": "b" * 40,
            "stage": "start",
            "expires_at": 2000,
            "candidate": september_authorization(identity),
            "versions": {entry["name"]: "v1" for entry in file_entries},
            "reception": run_id,
            "launch_bronze": True,
        }
    )
    gate_key = landing.gate_path(run_id, "start")
    s3 = _StreamingMemoryS3(gate_key, gate_doc, specs)
    table = MemoryTable(batch_id=SEPTEMBER)
    request = {
        "authorization": {
            "key": gate_key,
            "version_id": "gate-v1",
            "sha256": digest(gate_doc),
        }
    }

    tracemalloc.start()
    rss_before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    result = landing.ingest(
        s3, table, Destination(BUCKET, OWNER), "b" * 40, run_id, request, now=1000
    )
    rss_after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    _, peak_traced = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert result["batch_sha256"] == digest(canonical_json(identity))
    assert table.item["status"] == "PUBLISHED"
    assert len(s3.published) == 8
    # Con >24 MiB acumulados entre los 7 archivos, el pico queda en ~1 archivo.
    assert peak_traced < max_file_bytes * 2
    assert (rss_after - rss_before) * 1024 < max_file_bytes * 3
    assert list(tmp_path.iterdir()) == []


def test_botocore_put_object_accepts_bytearray_without_full_copy():
    class _PutHandler(http.server.BaseHTTPRequestHandler):
        def do_HEAD(self):
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_PUT(self):
            remaining = int(self.headers["Content-Length"])
            while remaining > 0:
                chunk = self.rfile.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
            self.send_response(200)
            self.send_header("x-amz-version-id", "v-loopback")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), _PutHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    # Subproceso con BOTO_DISABLE_CRT=true para replicar Lambda sin awscrt.
    probe = f"""
import hashlib, json, resource, tracemalloc
import boto3
from botocore.config import Config
from pipelines.ingestion.incremental_publication import Destination, LandingObjects

s3 = boto3.client(
    "s3",
    endpoint_url="http://127.0.0.1:{server.server_address[1]}",
    region_name="us-east-2",
    aws_access_key_id="mock",
    aws_secret_access_key="mock",
    config=Config(
        retries={{"total_max_attempts": 1}},
        s3={{"addressing_style": "path"}},
    ),
)
size = 16 * 1024 * 1024
payload = bytearray(b"a" * size)
sha256 = hashlib.sha256(payload).hexdigest()
objects = LandingObjects(s3, Destination("{BUCKET}", "{OWNER}"))
calls = {{"head": 0}}
def fake_head(key, obj_size, checksum):
    calls["head"] += 1
    return None if calls["head"] == 1 else "v-loopback"
objects.head = fake_head
tracemalloc.start()
rss_before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
version = objects.put_or_verify(
    "landing/incremental/lote=03/VENTAS_SEP2026.csv",
    payload,
    sha256,
    "text/csv",
    verify_only=False,
)
rss_after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
_, peak_traced = tracemalloc.get_traced_memory()
tracemalloc.stop()
metrics = {{
    "version": version,
    "peak_traced": peak_traced,
    "rss_delta": (rss_after - rss_before) * 1024,
}}
print(json.dumps(metrics))
"""
    try:
        completed = subprocess.run(
            [sys.executable, "-c", probe],
            env={**os.environ, "BOTO_DISABLE_CRT": "true"},
            capture_output=True,
            text=True,
            check=True,
        )
        metrics = json.loads(completed.stdout.strip())
        assert metrics["version"] == "v-loopback"
        assert metrics["peak_traced"] < 1024 * 1024
        assert metrics["rss_delta"] < 2 * 1024 * 1024
    finally:
        server.shutdown()
        server.server_close()
