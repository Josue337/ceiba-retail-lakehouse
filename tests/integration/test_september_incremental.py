"""D23.5.1 scenarios using only CSV files generated in pytest's temp directory."""

import csv
import json
from copy import deepcopy
from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import Mock

import pytest

from pipelines.bronze.incremental_manifest import (
    calculate_batch_sha256,
    expected_bronze_counts,
    expected_manifest_key,
    expected_source_key,
    load_september_contract,
    validate_manifest,
)
from pipelines.bronze.incremental_reader import LandingReference
from pipelines.ingestion import incremental_publication as landing
from pipelines.ingestion.incremental_source import (
    IngestionError,
    canonical_json,
    capture_september,
    digest,
    september_authorization,
)
from pipelines.ingestion.ingest_incremental import main
from pipelines.ingestion.september_contract import (
    SEPTEMBER,
    SEPTEMBER_CONTRACT,
    SEPTEMBER_TABLES,
    validate_profile,
)
from pipelines.silver.input_contract import validate_silver_input

STAMP = "2026-12-09T15:05:00+00:00"
PROFILE = {
    "encoding": "CP1252",
    "decimal_separator": ",",
    "grouping_separator": ".",
    "date_format": "%d/%m/%Y",
    "time_format": "%H:%M:%S",
    "schedule_time_format": "%H:%M",
    "timestamp_date_format": "%Y-%m-%d",
    "timestamp_time_format": "%H:%M:%S",
    "timestamp_separator": "T",
    "invoice_offset": "optional",
    "timestamp_offset": "optional",
    "offset_format": "colon_or_z",
    "null_tokens": ["", "NULL"],
    "true_tokens": ["SÍ"],
    "false_tokens": ["NO"],
    "gross_mapping": "approved_subtotal_before_discount_and_tax",
}
STORE = "00025"
PREFIX = "0007"
CUSTOMER = "00000099"
SKU = "000001"
BUCKET = "ceiba-synthetic"
OWNER = "000000000000"
LANDING_KEY = "artifacts/manifests/incremental/lote=03/_published.json"


def write_september_sources(root):
    folder = root / "lotes" / SEPTEMBER
    folder.mkdir(parents=True)
    invoices = [
        (
            STORE,
            PREFIX,
            f"{number:04}",
            "",
            "01/09/2026",
            clock,
            "2",
            "WEB",
            "CC",
            CUSTOMER,
            "1.000,00",
            "10,00",
            "190,00",
            "1.180,00",
            status,
            updated,
        )
        for number, clock, status, updated in (
            (1, "23:10:00", "E", "2026-09-03T03:30:00Z"),
            (2, "23:10:00-05:00", "E", "2026-09-01T22:30:00"),
            (3, "23:10:00-05:00", "A", "2026-09-04T03:30:00+00:00"),
        )
    ]
    rows = {
        "CLIENTES_SEP2026.csv": [
            (
                "CC",
                CUSTOMER,
                "Sintético",
                "",
                "NULL",
                "",
                "00008",
                "02/12/1990",
                "",
                "05001",
                "SÍ",
                "2026-09-01T09:00:00-04:00",
                "2026-09-01T10:01:00",
            )
        ],
        "DETALLE_SEP2026.csv": [
            (
                STORE,
                PREFIX,
                str(n),
                "1",
                SKU,
                "1,000",
                "1.000,00",
                "10,00",
                "190,00",
                "1.180,00",
            )
            for n in (1, 2, 3)
        ],
        "NOVEDADES_CAJAS_SEP2026.csv": [(STORE, "2", "POS", "000001", "NO")],
        "NOVEDADES_HORARIOS_SEP2026.csv": [
            (STORE, "2", "01/09/2026", "22:00", "02:00", "NO", "")
        ],
        "NOVEDADES_TIENDAS_SEP2026.csv": [
            (
                STORE,
                "Tienda ficticia",
                "MIN",
                "001",
                "05001",
                "Sintética",
                "",
                "4,650000",
                "-74,050000",
                "120,00",
                "A",
                "01/09/2026",
                "NULL",
                "000",
                "2026-09-01T00:00:00",
            )
        ],
        "PAGOS_SEP2026.csv": [
            (STORE, PREFIX, str(n), "1", "01", "980,00", "", "", "000011")
            for n in (1, 2, 3)
        ]
        + [
            (STORE, PREFIX, str(n), "2", "01", "200,00", "", "", "000012")
            for n in (1, 2, 3)
        ],
        "VENTAS_SEP2026.csv": [*invoices, invoices[0]],
    }
    for filename, records in rows.items():
        with (folder / filename).open("w", encoding="cp1252", newline="") as stream:
            writer = csv.writer(stream, delimiter=";")
            writer.writerow(SEPTEMBER_CONTRACT["files"][filename]["headers"])
            writer.writerows(records)
    return folder


@pytest.fixture
def directory(tmp_path):
    return write_september_sources(tmp_path)


def capture(directory):
    return capture_september(directory.parent.parent, deepcopy(PROFILE), enabled=True)


def approved_manifest(batch):
    approval = digest(canonical_json(september_authorization(batch.identity())))
    refs = [
        {
            **source.metadata(),
            "s3_key": expected_source_key(SEPTEMBER, source.name, allow_september=True),
            "version_id": f"synthetic-version-{index}",
        }
        for index, source in enumerate(batch.files)
    ]
    manifest = json.loads(
        landing.manifest_bytes(batch, STAMP, refs, approval_sha256=approval)
    )
    return manifest, approval


def test_capture_contract_and_reject_recomputed_unapproved_identity(directory):
    batch = capture(directory)
    manifest, approval = approved_manifest(batch)
    contract, contract_sha = load_september_contract()
    assert (
        validate_manifest(
            manifest, SEPTEMBER, contract, contract_sha, approval_sha256=approval
        )
        == manifest
    )
    assert set(expected_bronze_counts(manifest, contract)) == SEPTEMBER_TABLES
    assert manifest["totals"]["records"] == 17
    assert manifest["batch_sha256"] == batch.sha256 == capture(directory).sha256

    manifest["files"][0]["sha256"] = "1" * 64
    manifest["batch_sha256"] = calculate_batch_sha256(manifest)
    with pytest.raises(ValueError, match="batch authorization mismatch"):
        validate_manifest(
            manifest, SEPTEMBER, contract, contract_sha, approval_sha256=approval
        )


def test_default_gate_and_independent_verification(
    directory, tmp_path, monkeypatch, capsys
):
    root = directory.parent.parent
    profile_path = tmp_path / "profile.json"
    profile_path.write_text(json.dumps(PROFILE), encoding="utf-8")
    create_session = Mock(
        side_effect=AssertionError("Synthetic test must use no AWS session")
    )
    monkeypatch.setattr("boto3.Session", create_session)
    base = ["--batch", SEPTEMBER, "--data-dir", str(root)]
    assert main(base) == 1
    assert "SEPTEMBER_DISABLED" in capsys.readouterr().err
    enabled = [*base, "--enable-september", "--september-profile", str(profile_path)]
    assert main([*enabled, "--execute", "--bucket", BUCKET]) == 1
    assert "SEPTEMBER_AUTHORIZATION_REQUIRED" in capsys.readouterr().err
    assert main(enabled) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "CAPTURED"
    approved = [*enabled, "--september-approval-sha256", report["candidate_sha256"]]
    assert main(approved) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "VALIDATED"
    # Change a row without changing its count or byte length.
    source = directory / "NOVEDADES_CAJAS_SEP2026.csv"
    source.write_bytes(source.read_bytes().replace(b";POS;", b";SUP;"))
    assert main(approved) == 1
    assert "SEPTEMBER_AUTHORIZATION_MISMATCH" in capsys.readouterr().err
    create_session.assert_not_called()
    with pytest.raises(ValueError):
        LandingReference(BUCKET, SEPTEMBER, LANDING_KEY, "landing-v3", "a" * 64)


@pytest.mark.parametrize(
    "problem",
    [
        "extra_file",
        "missing_file",
        "extra_column",
        "missing_column",
        "invalid_encoding",
        "invalid_decimal",
    ],
)
def test_capture_rejects_invalid_inventory_or_csv(directory, problem):
    path = directory / "CLIENTES_SEP2026.csv"
    if problem == "extra_file":
        (directory / "EXTRA.csv").touch()
    elif problem == "missing_file":
        path.unlink()
    else:
        body = path.read_bytes()
        if problem == "extra_column":
            body = body.replace(b";UPDATED_AT", b";UPDATED_AT;EXTRA", 1)
        elif problem == "missing_column":
            body = body.replace(b";UPDATED_AT", b"", 1)
        elif problem == "invalid_decimal":
            path = directory / "DETALLE_SEP2026.csv"
            body = path.read_bytes().replace(b";1,000;", b";1,0001;", 1)
        else:
            body += b"\x81"
        path.write_bytes(body)
    with pytest.raises(IngestionError):
        capture(directory)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("grouping_separator", ","),
        ("null_tokens", ["0"]),
        ("false_tokens", ["SÍ"]),
        ("date_format", "infer"),
        ("encoding", "auto"),
    ],
)
def test_profile_rejects_ambiguity(field, value):
    with pytest.raises(ValueError):
        validate_profile({**PROFILE, field: value})


def test_silver_batch_sets_are_versioned_and_september_is_explicit():
    def reference(key):
        return {
            "manifest_key": key,
            "manifest_version_id": "v1",
            "manifest_sha256": "a" * 64,
        }

    sources = {
        "historical": reference("bronze/manifests/historical/test.json"),
        **{
            n: reference(f"bronze/incremental/lote={n}/runs/{'b' * 32}/_published.json")
            for n in ("01", "02", "03")
        },
    }
    v2 = {
        "schema_version": "2.0.0",
        "stage": "silver-input",
        "sources": sources,
        "september_approval_sha256": "c" * 64,
        "quarantine_authorization": {
            "key": "manifests/authorizations/test.json",
            "version_id": "v1",
            "sha256": "d" * 64,
        },
    }
    assert validate_silver_input(v2) == v2
    unapproved = deepcopy(v2)
    unapproved.pop("september_approval_sha256")
    with pytest.raises(ValueError):
        validate_silver_input(unapproved)
    unapproved["schema_version"] = "1.0.0"
    with pytest.raises(ValueError):
        validate_silver_input(unapproved)
    unapproved["sources"].pop("03")
    assert validate_silver_input(unapproved) == unapproved
    assert expected_manifest_key("03", allow_september=True) == LANDING_KEY


@pytest.fixture(scope="module")
def spark():
    pytest.importorskip("pyspark")
    from pyspark.sql import SparkSession

    session = (
        SparkSession.builder.master("local[2]")
        .appName("ceiba-d2351-synthetic")
        .config("spark.ui.enabled", "false")
        .config("spark.driver.bindAddress", "127.0.0.1")
        .config("spark.sql.shuffle.partitions", "2")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.ansi.enabled", "true")
        .getOrCreate()
    )
    session.sparkContext.setLogLevel("ERROR")
    yield session
    session.stop()


@pytest.fixture(scope="module")
def bronze(spark, tmp_path_factory):
    from pipelines.bronze.incremental_distributed import transform_verified_batch

    batch = capture(
        write_september_sources(tmp_path_factory.mktemp("september-bronze"))
    )
    manifest, approval = approved_manifest(batch)
    sources = {source.name: source.content for source in batch.files}
    with pytest.raises(ValueError, match="Unsupported official batch"):
        transform_verified_batch(spark, manifest, sources)
    changed = dict(sources)
    changed["NOVEDADES_CAJAS_SEP2026.csv"] = changed[
        "NOVEDADES_CAJAS_SEP2026.csv"
    ].replace(b"POS", b"SUP")
    with pytest.raises(ValueError, match="checksum"):
        transform_verified_batch(spark, manifest, changed, approval_sha256=approval)
    tables = transform_verified_batch(
        spark, manifest, sources, approval_sha256=approval
    )
    yield {name: frame.cache() for name, frame in tables.items()}
    for frame in tables.values():
        frame.unpersist()


def test_bronze_operational_schema_utc_and_parquet(spark, bronze, tmp_path):
    from pipelines.silver.parquet_reader import read_parquet_table

    assert set(bronze) == SEPTEMBER_TABLES
    invoice = bronze["factura"].filter("numero = 1").collect()
    assert len(invoice) == 2
    assert invoice[0]._hash_registro == invoice[1]._hash_registro
    assert invoice[0]._lote == "03" and invoice[0]._origen == "archivo"
    assert invoice[0].fecha_hora.astimezone(UTC) == datetime(
        2026, 9, 2, 4, 10, tzinfo=UTC
    )
    assert invoice[0].prefijo == PREFIX and invoice[0].cod_tienda == STORE
    assert invoice[0].subtotal == Decimal("1000.00")
    assert bronze["factura"].filter("numero = 2").first().fecha_hora.astimezone(
        UTC
    ) == invoice[0].fecha_hora.astimezone(UTC)
    detail = bronze["detalle_factura"].first()
    assert detail.sku == SKU and detail.cantidad == Decimal("1.000")
    assert bronze["pago_factura"].first().num_autorizacion == "000011"
    client = bronze["cliente"].first()
    assert client.numero_documento == CUSTOMER and client.celular == "00008"
    assert client.autoriza_datos is True and client.razon_social is None
    assert client.fecha_nacimiento == date(1990, 12, 2)
    assert client.fecha_registro.astimezone(UTC) == datetime(2026, 9, 1, 13, tzinfo=UTC)
    assert client.updated_at.astimezone(UTC) == datetime(2026, 9, 1, 15, 1, tzinfo=UTC)
    assert bronze["caja"].first().activa is False
    path = tmp_path / "empty-caja"
    bronze["caja"].limit(0).write.parquet(str(path))
    parquet = [str(file) for file in path.glob("*.parquet")]
    empty = read_parquet_table(spark, parquet, "caja", 0, allow_empty=True)
    assert empty.count() == 0


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        ("decimal(10,3)", "1,1234"),
        ("decimal(14,2)", "1.000.000.000.000,00"),
        ("decimal(14,2)", "1000.00"),
        ("decimal(14,2)", "12.34,56"),
        ("date", "2026/09/01"),
        ("date", "31/09/2026"),
        ("timestamp", "2026-09-01T10:00:00-00:00"),
        ("timestamp", "2026-09-01T25:00:00"),
        ("boolean", "sí"),
        ("string", "NULL"),
    ],
)
def test_strict_conversions(kind, value):
    from pipelines.ingestion.september_contract import convert_value

    with pytest.raises(ValueError):
        convert_value(
            value, {"name": "field", "spark_type": kind, "nullable": False}, PROFILE
        )


def test_bogota_clock_transition_requires_an_explicit_offset():
    from pipelines.ingestion.september_contract import convert_value

    field = {"name": "updated_at", "spark_type": "timestamp", "nullable": False}
    time = "1993-02-06T23:00:00"
    with pytest.raises(ValueError, match="Ambiguous or nonexistent"):
        convert_value(time, field, PROFILE)
    assert convert_value(f"{time}-05:00", field, PROFILE) == datetime(
        1993, 2, 7, 4, tzinfo=UTC
    )


def test_landing_publish_is_versioned_immutable_and_idempotent(directory, monkeypatch):
    from io import BytesIO

    from botocore.exceptions import ClientError

    from pipelines.bronze.incremental_reader import read_published_batch

    batch = capture(directory)
    _, approval = approved_manifest(batch)
    monkeypatch.setattr(landing, "now_epoch", lambda: 1796828700)
    objects, control = {}, {}
    s3 = Mock()
    table = Mock()
    s3.get_bucket_versioning.return_value = {"Status": "Enabled"}
    table.put_item.side_effect = lambda *, Item, **_: control.update(Item=Item)
    table.get_item.side_effect = lambda **_: deepcopy(control)

    def put_object(Key, Body, IfNoneMatch, **options):
        assert Key not in objects and IfNoneMatch == "*"
        version = f"v{len(objects) + 1}"
        objects[Key] = {
            **options,
            "VersionId": version,
            "Body": Body,
        }
        return {"VersionId": version}

    def head_object(Key, **_):
        if Key not in objects:
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")
        return objects[Key]

    def get_object(Key, VersionId, **_):
        saved = objects[Key]
        assert saved["VersionId"] == VersionId
        return {**saved, "Body": BytesIO(saved["Body"])}

    s3.put_object.side_effect = put_object
    s3.head_object.side_effect = head_object
    s3.get_object.side_effect = get_object
    destination = landing.Destination(BUCKET, OWNER)
    with pytest.raises(IngestionError, match="AUTHORIZATION_MISMATCH"):
        landing.publish(batch, destination, s3, table)
    s3.get_bucket_versioning.assert_not_called()

    published = landing.publish(batch, destination, s3, table, approval_sha256=approval)
    retried = landing.publish(batch, destination, s3, table, approval_sha256=approval)
    assert (
        published["status"] == "PUBLISHED" and retried["status"] == "ALREADY_PUBLISHED"
    )
    assert published["manifest_sha256"] == retried["manifest_sha256"]
    assert s3.put_object.call_count == 8
    reference = LandingReference(
        BUCKET,
        SEPTEMBER,
        published["manifest_key"],
        published["manifest_version_id"],
        published["manifest_sha256"],
        approval,
    )
    verified, downloaded = read_published_batch(s3, table, reference)
    assert verified["authorization_sha256"] == approval
    assert downloaded == {source.name: source.content for source in batch.files}
    assert len({entry["version_id"] for entry in verified["files"]}) == 7


def test_silver_master_conflicts_and_schedule_intervals(bronze):
    from pyspark.sql import functions as F

    from pipelines.silver.deduplication import deduplicate
    from pipelines.silver.september_quality import validate_schedules

    stores = bronze["tienda"]
    conflicting = stores.unionByName(
        stores.withColumn("nombre", F.lit("Otra tienda ficticia"))
    )
    assert deduplicate(conflicting, "tienda")["conflicts"].count() == 2

    old_store = stores.withColumn("_lote", F.lit("historical")).withColumn(
        "updated_at", F.lit("2026-09-15 10:00:00").cast("timestamp")
    )
    selected = deduplicate(old_store.unionByName(stores), "tienda")["clean"]
    assert selected.first()._lote == "historical"

    registers = bronze["caja"]
    old_register = registers.withColumn("_lote", F.lit("historical")).withColumn(
        "activa", F.lit(True)
    )
    result = deduplicate(
        old_register.unionByName(registers), "caja", september_masters=True
    )
    assert result["clean"].first().activa is False
    assert result["superseded"].first().activa is True
    conflict = registers.unionByName(registers.withColumn("activa", F.lit(True)))
    assert (
        deduplicate(conflict, "caja", september_masters=True)["conflicts"].count() == 2
    )

    current = bronze["horario_tienda"]
    previous_open = current.withColumn("_lote", F.lit("historical")).withColumn(
        "vigente_desde", F.lit("2026-01-01").cast("date")
    )
    previous_closed = previous_open.withColumn("_lote", F.lit("03")).withColumn(
        "vigente_hasta", F.lit("2026-08-31").cast("date")
    )
    with pytest.raises(ValueError, match="Overlapping"):
        validate_schedules(previous_open.unionByName(current))
    result = deduplicate(
        previous_open.unionByName(previous_closed).unionByName(current),
        "horario_tienda",
        september_masters=True,
    )
    assert result["conflicts"].count() == 0
    assert result["superseded"].first().vigente_hasta is None
    assert {
        row.vigente_desde: row.vigente_hasta for row in result["clean"].collect()
    } == {
        date(2026, 1, 1): date(2026, 8, 31),
        date(2026, 9, 1): None,
    }
    validate_schedules(result["clean"])
    with pytest.raises(ValueError, match="dates or hours"):
        validate_schedules(
            current.withColumn("vigente_hasta", F.lit("2026-08-31").cast("date"))
        )


def operational_frame(spark, table, rows=()):
    from pipelines.bronze.historical import CONTRACTS, add_metadata

    fields = CONTRACTS[table]["fields"]
    schema = ", ".join(f"{f['name']} {f['spark_type']}" for f in fields)
    defaults = {
        "string": "SYN",
        "boolean": True,
        "smallint": 1,
        "date": date(2026, 1, 1),
    }
    values = []
    for row in rows:
        record = []
        for field in fields:
            kind = field["spark_type"]
            if field["name"] in row:
                value = row[field["name"]]
            elif field["nullable"]:
                value = None
            elif kind.startswith("decimal"):
                value = Decimal(0)
            else:
                value = defaults[kind]
            record.append(value)
        values.append(tuple(record))
    return add_metadata(spark.createDataFrame(values, schema), table, STAMP)


def test_september_silver_families_and_gold_new_store(spark, bronze):
    from pyspark.sql import functions as F

    from pipelines.gold.dimensions import (
        build_schedule_dimension,
        build_store_dimension,
    )
    from pipelines.gold.facts import build_invoice_fact, build_target_fact
    from pipelines.silver.catalogs import MONTHS
    from pipelines.silver.contracts import CONTRACTS, INCREMENTAL_TABLES
    from pipelines.silver.execution import INVENTORY, validate_candidates
    from pipelines.silver.invoker import EMPTY_QUARANTINE
    from pipelines.silver.pipeline import prepare_candidates
    from pipelines.silver.september_quality import validate_september_outputs

    seed = {
        "canal_venta": [{"cod_canal": "WEB"}],
        "medio_pago": [{"cod_medio_pago": "01"}],
        "producto": [{"sku": SKU}],
        "zona_comercial": [{"cod_zona": "001"}],
    }
    historical = {
        table: operational_frame(spark, table, seed.get(table, ()))
        for table in CONTRACTS
    }
    metadata = {
        "_hash_registro": "a" * 64,
        "_origen": "archivo",
        "_lote": "historical",
        "_fecha_ingesta": date(2026, 1, 1),
    }
    catalogs = {
        "divipola_geografia": spark.createDataFrame(
            [
                {
                    **metadata,
                    "_fuente": "divipola_geografia",
                    "codigo_departamento": "05",
                    "codigo_municipio": "05001",
                    "nombre_municipio": "Sintético",
                    "nombre_departamento": "Sintético",
                    "region": "Sintética",
                    "latitud": "4.65",
                    "longitud": "-74.05",
                }
            ]
        ),
        "festivos_colombia": spark.createDataFrame(
            [
                {
                    **metadata,
                    "_fuente": "festivos_colombia",
                    "fecha": "2026-09-01",
                    "nombre_del_festivo": "Sintético",
                }
            ]
        ),
        "metas_venta": spark.createDataFrame(
            [
                {
                    **metadata,
                    "_fuente": "metas_venta",
                    "codigo_tienda": STORE,
                    "tienda": "Ficticia",
                    **{
                        f"{month}_{year}": "5230.19"
                        for month in MONTHS
                        for year in ("25", "26")
                    },
                }
            ]
        ),
    }
    lote_01 = {table: bronze[table].limit(0) for table in INCREMENTAL_TABLES}
    lote_02 = {
        table: bronze[table].filter("numero in (2, 3)").withColumn("_lote", F.lit("02"))
        if table != "cliente"
        else bronze[table].limit(0)
        for table in INCREMENTAL_TABLES
    }
    lote_02["factura"] = (
        lote_02["factura"]
        .withColumn(
            "updated_at",
            F.when(F.col("numero") == 2, F.lit("2026-09-04 12:00:00"))
            .otherwise(F.lit("2026-09-01 12:00:00"))
            .cast("timestamp"),
        )
        .withColumn("estado", F.lit("E"))
    )

    result = prepare_candidates(
        {"operational": historical, "catalogs": catalogs},
        lote_01,
        lote_02,
        lote_03=bronze,
        retain_family_frame=lambda frame: frame.cache(),
    )
    result["family_selection"]["candidate_tables"] = {
        name: frame.localCheckpoint(eager=True)
        for name, frame in result["family_selection"]["candidate_tables"].items()
    }
    result["clean_non_family_tables"] = {
        name: frame.localCheckpoint(eager=True)
        for name, frame in result["clean_non_family_tables"].items()
    }
    outputs, quarantine = validate_candidates(spark, result, EMPTY_QUARANTINE)
    assert sum(map(len, INVENTORY.values())) == 17
    assert set(outputs["operational"]) == INVENTORY["operational"]
    assert quarantine["family_count"] == 0
    selected = outputs["operational"]["factura"]
    assert {(row.numero, row._lote, row.estado) for row in selected.collect()} == {
        (1, "03", "E"),
        (2, "02", "E"),
        (3, "03", "A"),
    }
    assert result["invoice_candidates"]["duplicates"].filter("numero = 1").count() == 1
    assert (
        result["cross_batch_comparison"]["payments"]
        .filter("previous_batch = '02' and current_batch = '03'")
        .count()
        == 2
    )
    assert outputs["operational"]["pago_factura"].count() == 6
    tables = outputs["operational"]
    normalized_catalogs = outputs["catalogs"]
    invalid = selected.withColumn("cod_tienda", F.lit("MISSING"))
    with pytest.raises(ValueError, match="factura store"):
        validate_september_outputs({**tables, "factura": invalid}, normalized_catalogs)
    wrong_gross = selected.withColumn(
        "subtotal", F.lit("1111.11").cast("decimal(14,2)")
    )
    with pytest.raises(ValueError, match="subtotal does not reconcile"):
        validate_september_outputs(
            {**tables, "factura": wrong_gross}, normalized_catalogs
        )
    stores = build_store_dimension(
        tables["tienda"],
        tables["zona_comercial"],
        normalized_catalogs["divipola_geografia"],
    )
    schedules = build_schedule_dimension(tables["horario_tienda"])
    assert stores.first().cod_tienda == schedules.first().cod_tienda == STORE
    assert schedules.first().hora_cierre == "02:00:00"
    targets = normalized_catalogs["metas_venta"].filter("mes = DATE '2026-09-01'")
    assert build_target_fact(targets, stores.limit(0))["unmatched"].count() == 1
    assert build_target_fact(targets, stores)["matched"].first().meta_venta == Decimal(
        "5230.19"
    )
    invoice = (
        build_invoice_fact(selected, b"x" * 32, "utc").filter("numero = 1").first()
    )
    assert (invoice.fecha_id, invoice.hora_id, invoice.total) == (
        20260901,
        1390,
        Decimal("1180.00"),
    )
    compat = build_invoice_fact(selected, b"x" * 32, "bogota_wall_clock").filter(
        "numero = 1"
    )
    assert compat.first().hora_id == invoice.hora_id


def test_silver_verifies_bronze_inventory_against_approved_landing(bronze, directory):
    from io import BytesIO

    from pipelines.bronze.incremental_job import verify_published
    from pipelines.bronze.incremental_writer import output_prefix
    from pipelines.silver.bronze_reader import read_bronze_publication

    s3, control = Mock(), Mock()
    s3.get_bucket_versioning.return_value = {"Status": "Enabled"}
    landing_manifest, approval = approved_manifest(capture(directory))
    contract, _ = load_september_contract()
    counts = expected_bronze_counts(landing_manifest, contract)
    landing_bytes = canonical_json(landing_manifest)
    run_id = "a" * 32
    bronze_key = f"bronze/incremental/lote=03/runs/{run_id}/_published.json"
    identity = {
        "batch_id": SEPTEMBER,
        "batch_sha256": landing_manifest["batch_sha256"],
        "landing_manifest_key": LANDING_KEY,
        "landing_manifest_version_id": "v-landing",
        "landing_manifest_sha256": digest(landing_bytes),
    }
    objects = {}
    reports = []
    for table, frame in bronze.items():
        prefix = output_prefix(SEPTEMBER, run_id, table, allow_september=True)
        entry = {
            "key": f"{prefix}part-000.parquet",
            "version_id": f"v-{table}",
            "size_bytes": 10,
            "etag": '"synthetic"',
        }
        objects[entry["key"]] = entry
        reports.append(
            {
                "table": table,
                "rows": counts[table],
                "parquet_uri": f"s3://{BUCKET}/{prefix}",
                "schema": frame.schema.jsonValue(),
                "objects": [entry],
            }
        )
    publication = {
        **identity,
        "schema_version": "2.0.0",
        "stage": "bronze",
        "status": "PUBLISHED",
        "execution_id": run_id,
        "ingested_at": STAMP,
        "authorization_sha256": approval,
        "tables": reports,
        "total_rows": sum(counts.values()),
    }

    def register_publication():
        body = canonical_json(publication)
        reference = {
            "manifest_key": bronze_key,
            "manifest_version_id": "v-bronze",
            "manifest_sha256": digest(body),
        }
        control.get_item.return_value = {
            "Item": {
                **identity,
                **reference,
                "stage": "bronze",
                "status": "PUBLISHED",
                "destination_bucket": BUCKET,
                "destination_owner": OWNER,
            }
        }

        def get_object(Key, VersionId, **kwargs):
            assert kwargs["ExpectedBucketOwner"] == OWNER
            if Key == LANDING_KEY:
                assert VersionId == "v-landing"
                payload = landing_bytes
            else:
                assert (Key, VersionId) == (bronze_key, "v-bronze")
                payload = body
            return {
                "VersionId": VersionId,
                "Body": BytesIO(payload),
                "ContentLength": len(payload),
                "ServerSideEncryption": "AES256",
            }

        s3.get_object.side_effect = get_object
        return reference

    def head(Key, **_):
        entry = objects[Key]
        return {
            "VersionId": entry["version_id"],
            "ContentLength": entry["size_bytes"],
            "ETag": entry["etag"],
            "ServerSideEncryption": "AES256",
        }

    def list_objects(Prefix, **_):
        return [
            {
                "Contents": [
                    {"Key": key, "Size": value["size_bytes"], "ETag": value["etag"]}
                    for key, value in objects.items()
                    if key.startswith(Prefix)
                ]
            }
        ]

    s3.head_object.side_effect = head
    s3.get_paginator.return_value.paginate.side_effect = list_objects

    reference = register_publication()
    with pytest.raises(ValueError, match="authorization is required"):
        read_bronze_publication(s3, control, SEPTEMBER, BUCKET, OWNER, reference)
    s3.get_object.assert_not_called()
    verified = read_bronze_publication(
        s3,
        control,
        SEPTEMBER,
        BUCKET,
        OWNER,
        reference,
        september_approval_sha256=approval,
    )
    assert verified["manifest"] == publication
    landing_reference = LandingReference(
        BUCKET, SEPTEMBER, LANDING_KEY, "v-landing", digest(landing_bytes), approval
    )
    assert verify_published(
        s3, landing_reference, OWNER, verified["control"], counts
    ) == {"batch_id": SEPTEMBER, "status": "ALREADY_PUBLISHED", "rows": 17}
    s3.put_object.assert_not_called()
    publication["tables"][0]["rows"] += 1
    publication["total_rows"] += 1
    with pytest.raises(ValueError, match="total count mismatch"):
        read_bronze_publication(
            s3,
            control,
            SEPTEMBER,
            BUCKET,
            OWNER,
            register_publication(),
            september_approval_sha256=approval,
        )
