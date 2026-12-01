"""Normalize reference catalogs for dimensional modeling."""

from pyspark.sql import functions as F

from pipelines.silver.contracts import METADATA_COLUMNS

MONTHS = (
    "ene",
    "feb",
    "mar",
    "abr",
    "may",
    "jun",
    "jul",
    "ago",
    "sep",
    "oct",
    "nov",
    "dic",
)


def require_unique(df, keys, name):
    if df.groupBy(*keys).count().filter(F.col("count") > 1).limit(1).count():
        raise ValueError(f"Duplicate catalog keys: {name}")


def require_keys(df, keys, name):
    for key in keys:
        invalid = df.filter(
            F.col(key).isNull() | (F.length(F.trim(F.col(key).cast("string"))) == 0)
        )

        if invalid.limit(1).count():
            raise ValueError(f"Invalid catalog key: {name}.{key}")


def normalize_geography(df):
    name = "divipola_geografia"

    df = df.withColumn("latitud", F.col("latitud").cast("decimal(9,6)")).withColumn(
        "longitud", F.col("longitud").cast("decimal(9,6)")
    )

    require_keys(
        df,
        ["codigo_departamento", "codigo_municipio"],
        name,
    )

    invalid = df.filter(
        ~F.col("codigo_departamento").rlike(r"^[0-9]{2}$")
        | ~F.col("codigo_municipio").rlike(r"^[0-9]{5}$")
    )

    if invalid.limit(1).count():
        raise ValueError("Invalid DIVIPOLA codes")

    require_unique(df, ["codigo_municipio"], name)

    return df


def normalize_holidays(df):
    df = df.withColumn("fecha", F.to_date("fecha", "yyyy-MM-dd"))

    keys = ["fecha", "nombre_del_festivo"]

    require_keys(df, keys, "festivos_colombia")
    require_unique(df, keys, "festivos_colombia")

    return df


def normalize_targets(df):
    require_keys(df, ["codigo_tienda"], "metas_venta")
    require_unique(df, ["codigo_tienda"], "metas_venta")

    months = []

    for year in (2025, 2026):
        for number, month in enumerate(MONTHS, start=1):
            column = f"{month}_{str(year)[-2:]}"

            months.append(
                F.struct(
                    F.lit(f"{year}-{number:02d}-01").cast("date").alias("mes"),
                    F.col(column).cast("decimal(18,2)").alias("meta_venta"),
                )
            )

    result = df.select(
        "codigo_tienda",
        "tienda",
        *METADATA_COLUMNS,
        F.explode(F.array(*months)).alias("periodo"),
    ).select(
        "codigo_tienda",
        "tienda",
        "periodo.mes",
        "periodo.meta_venta",
        *METADATA_COLUMNS,
    )

    require_unique(
        result,
        ["codigo_tienda", "mes"],
        "metas_venta",
    )

    return result


def normalize_catalogs(catalogs):
    expected = {
        "divipola_geografia",
        "festivos_colombia",
        "metas_venta",
    }

    if set(catalogs) != expected:
        raise ValueError("Incomplete reference catalogs")

    return {
        "divipola_geografia": normalize_geography(catalogs["divipola_geografia"]),
        "festivos_colombia": normalize_holidays(catalogs["festivos_colombia"]),
        "metas_venta": normalize_targets(catalogs["metas_venta"]),
    }
