"""Build analytical dimensions from validated Silver inputs."""

from datetime import date

from pyspark.sql import functions as F


def require_unique(df, keys, name):
    duplicates = df.groupBy(*keys).count().filter(F.col("count") > 1)

    if duplicates.limit(1).count():
        raise ValueError(f"Duplicate dimension keys: {name}")

    return df


def build_date_dimension(spark, holidays):
    start = date(2025, 1, 1)
    end = date(2026, 12, 31)

    calendar = spark.range((end - start).days + 1).select(
        F.date_add(
            F.lit(start),
            F.col("id").cast("int"),
        ).alias("fecha")
    )

    holiday_names = holidays.groupBy("fecha").agg(
        F.concat_ws(
            " / ",
            F.sort_array(F.collect_set("nombre_del_festivo")),
        ).alias("nombre_festivo")
    )

    return (
        calendar.join(holiday_names, "fecha", "left")
        .withColumn(
            "fecha_id",
            F.date_format("fecha", "yyyyMMdd").cast("int"),
        )
        .withColumn("anio", F.year("fecha"))
        .withColumn("mes", F.month("fecha"))
        .withColumn("trimestre", F.quarter("fecha"))
        .withColumn("dia", F.dayofmonth("fecha"))
        .withColumn(
            "dia_semana",
            F.pmod(F.dayofweek("fecha") + 5, F.lit(7)) + 1,
        )
        .withColumn(
            "es_fin_semana",
            F.col("dia_semana").isin(6, 7),
        )
        .withColumn(
            "es_festivo",
            F.col("nombre_festivo").isNotNull(),
        )
        .select(
            "fecha_id",
            "fecha",
            "anio",
            "mes",
            "trimestre",
            "dia",
            "dia_semana",
            "es_fin_semana",
            "es_festivo",
            "nombre_festivo",
        )
    )


def build_time_dimension(spark):
    return (
        spark.range(1440)
        .withColumn("hora_id", F.col("id").cast("smallint"))
        .withColumn(
            "hora",
            F.floor(F.col("id") / 60).cast("smallint"),
        )
        .withColumn(
            "minuto",
            (F.col("id") % 60).cast("smallint"),
        )
        .withColumn(
            "franja_horaria",
            F.when(F.col("hora") < 6, "Madrugada")
            .when(F.col("hora") < 12, "Manana")
            .when(F.col("hora") < 18, "Tarde")
            .otherwise("Noche"),
        )
        .select(
            "hora_id",
            "hora",
            "minuto",
            "franja_horaria",
        )
    )


def build_store_dimension(stores, zones, geography):
    zones = require_unique(zones, ["cod_zona"], "zona_comercial")

    geography = require_unique(geography, ["codigo_municipio"], "divipola")

    zones = zones.select(
        "cod_zona",
        F.col("nombre").alias("zona"),
    )

    geography = geography.select(
        F.col("codigo_municipio").alias("cod_municipio_dane"),
        F.col("nombre_municipio").alias("municipio"),
        F.col("nombre_departamento").alias("departamento"),
        "region",
    )

    result = (
        stores.join(zones, "cod_zona", "left")
        .join(geography, "cod_municipio_dane", "left")
        .select(
            "cod_tienda",
            "nombre",
            "formato",
            "cod_zona",
            "zona",
            "cod_municipio_dane",
            "municipio",
            "departamento",
            "region",
            "latitud",
            "longitud",
            "area_venta_m2",
            "estado",
            "fecha_apertura",
            "fecha_cierre",
        )
    )

    return require_unique(result, ["cod_tienda"], "dim_tienda")


def build_product_dimension(products, categories, brands):
    categories = require_unique(categories, ["cod_categoria"], "categoria")

    brands = require_unique(brands, ["cod_marca"], "marca")

    parents = categories.select(
        F.col("cod_categoria").alias("cod_categoria_padre"),
        F.col("nombre").alias("categoria_padre"),
    )

    categories = categories.select(
        "cod_categoria",
        "cod_categoria_padre",
        F.col("nombre").alias("categoria"),
    ).join(parents, "cod_categoria_padre", "left")

    brands = brands.select(
        "cod_marca",
        F.col("nombre").alias("marca"),
        "es_marca_propia",
    )

    result = (
        products.join(categories, "cod_categoria", "left")
        .join(brands, "cod_marca", "left")
        .select(
            "sku",
            "descripcion",
            "cod_categoria",
            "categoria",
            "categoria_padre",
            "cod_marca",
            "marca",
            "es_marca_propia",
            "unidad_medida",
            "es_granel",
            "tarifa_iva",
            "activo",
        )
    )

    return require_unique(result, ["sku"], "dim_producto")


def build_channel_dimension(channels):
    return require_unique(
        channels.select(
            "cod_canal",
            "nombre",
            "es_digital",
        ),
        ["cod_canal"],
        "dim_canal",
    )


def build_payment_dimension(methods):
    return require_unique(
        methods.select(
            "cod_medio_pago",
            "nombre",
            "tipo",
        ),
        ["cod_medio_pago"],
        "dim_medio_pago",
    )


def build_schedule_dimension(schedules):
    result = schedules.select(
        "cod_tienda",
        "dia_semana",
        "vigente_desde",
        "vigente_hasta",
        "hora_apertura",
        "hora_cierre",
        "es_24h",
    )

    return require_unique(
        result,
        ["cod_tienda", "dia_semana", "vigente_desde"],
        "dim_horario_tienda",
    )


def build_dimensions(spark, silver):
    tables = silver["clean_non_family_tables"]
    catalogs = silver["catalogs"]

    return {
        "dim_fecha": build_date_dimension(spark, catalogs["festivos_colombia"]),
        "dim_hora": build_time_dimension(spark),
        "dim_tienda": build_store_dimension(
            tables["tienda"],
            tables["zona_comercial"],
            catalogs["divipola_geografia"],
        ),
        "dim_producto": build_product_dimension(
            tables["producto"],
            tables["categoria"],
            tables["marca"],
        ),
        "dim_canal": build_channel_dimension(tables["canal_venta"]),
        "dim_medio_pago": build_payment_dimension(tables["medio_pago"]),
        "dim_horario_tienda": build_schedule_dimension(tables["horario_tienda"]),
    }
