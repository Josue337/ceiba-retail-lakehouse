"""Physical Parquet validation using Spark."""

from datetime import datetime

import pytest

pytest.importorskip("pyspark")

from pyspark.sql import SparkSession  # noqa: E402
from pyspark.sql import functions as F  # noqa: E402

from pipelines.silver.contracts import expected_columns  # noqa: E402
from pipelines.silver.parquet_reader import read_parquet_table  # noqa: E402


@pytest.fixture(scope="module")
def spark():
    session = (
        SparkSession.builder.master("local[2]")
        .appName("silver-parquet-reader-tests")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.shuffle.partitions", "2")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.ansi.enabled", "true")
        .getOrCreate()
    )

    session.sparkContext.setLogLevel("ERROR")

    yield session

    session.stop()


@pytest.fixture
def customer_data(spark):
    schema = """
        tipo_documento string,
        numero_documento string,
        nombres string,
        apellidos string,
        razon_social string,
        email string,
        celular string,
        fecha_nacimiento date,
        genero string,
        cod_municipio_dane string,
        autoriza_datos boolean,
        fecha_registro timestamp,
        updated_at timestamp,
        _hash_registro string,
        _origen string,
        _fuente string,
        _lote string,
        _fecha_ingesta timestamp
    """

    timestamp = datetime(2026, 7, 1, 12)

    rows = [
        (
            "CC",
            number,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            "11001",
            True,
            timestamp,
            timestamp,
            "a" * 64,
            "synthetic-test",
            "cliente",
            "01",
            timestamp,
        )
        for number in ("TEST001", "TEST002")
    ]

    return spark.createDataFrame(rows, schema)


def write_parquet(df, tmp_path):
    destination = tmp_path / "parquet"

    df.coalesce(1).write.mode("error").parquet(str(destination))

    return sorted(str(path) for path in destination.glob("*.parquet"))


def test_read_valid_parquet(spark, customer_data, tmp_path):
    paths = write_parquet(customer_data, tmp_path)

    result = read_parquet_table(spark, paths, "cliente", 2)

    assert result.count() == 2

    assert tuple(result.columns) == expected_columns("cliente")

    assert result.schema.simpleString() == customer_data.schema.simpleString()

    assert result.exceptAll(customer_data).count() == 0
    assert customer_data.exceptAll(result).count() == 0


def test_reject_wrong_count(spark, customer_data, tmp_path):
    paths = write_parquet(customer_data, tmp_path)

    with pytest.raises(ValueError, match="row count"):
        read_parquet_table(spark, paths, "cliente", 3)


def test_reject_missing_column(spark, customer_data, tmp_path):
    df = customer_data.drop("numero_documento")

    paths = write_parquet(df, tmp_path)

    with pytest.raises(ValueError, match="schema"):
        read_parquet_table(spark, paths, "cliente", 2)


def test_reject_wrong_type(spark, customer_data, tmp_path):
    df = customer_data.withColumn(
        "autoriza_datos",
        F.col("autoriza_datos").cast("string"),
    )

    paths = write_parquet(df, tmp_path)

    with pytest.raises(ValueError, match="schema"):
        read_parquet_table(spark, paths, "cliente", 2)


def test_reject_invalid_metadata(spark, customer_data, tmp_path):
    df = customer_data.withColumn("_hash_registro", F.lit("invalid"))

    paths = write_parquet(df, tmp_path)

    with pytest.raises(ValueError):
        read_parquet_table(spark, paths, "cliente", 2)


def test_reject_duplicate_paths(spark, customer_data, tmp_path):
    paths = write_parquet(customer_data, tmp_path)

    with pytest.raises(ValueError, match="paths"):
        read_parquet_table(spark, paths + paths, "cliente", 2)


def test_reject_empty_paths(spark):
    with pytest.raises(ValueError, match="paths"):
        read_parquet_table(spark, [], "cliente", 2)


@pytest.mark.parametrize("rows", [0, -1, True])
def test_reject_invalid_expected_count(spark, rows):
    with pytest.raises(ValueError, match="row count"):
        read_parquet_table(
            spark,
            ["/tmp/test.parquet"],
            "cliente",
            rows,
        )


def test_reject_non_utc_session(spark, customer_data, tmp_path):
    paths = write_parquet(customer_data, tmp_path)

    spark.conf.set(
        "spark.sql.session.timeZone",
        "America/Bogota",
    )

    try:
        with pytest.raises(ValueError, match="UTC"):
            read_parquet_table(spark, paths, "cliente", 2)
    finally:
        spark.conf.set("spark.sql.session.timeZone", "UTC")
