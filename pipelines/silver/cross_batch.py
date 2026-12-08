"""Compare invoice child records across source batches."""

from pyspark.sql import functions as F

from pipelines.silver.contracts import (
    BRONZE_BATCH_PRIORITY,
    INVOICE_KEY,
    business_key,
)

BATCH_KEY = [*INVOICE_KEY, "_lote"]

METADATA = {
    "_hash_registro",
    "_origen",
    "_fuente",
    "_lote",
    "_fecha_ingesta",
}


def child_signatures(df, table):
    keys = list(business_key(table))

    payload_columns = sorted(set(df.columns) - METADATA)

    key_signature = F.to_json(
        F.struct(*[F.col(c) for c in keys]),
        options={"ignoreNullFields": "false"},
    )

    payload_signature = F.sha2(
        F.to_json(
            F.struct(*[F.col(c) for c in payload_columns]),
            options={"ignoreNullFields": "false"},
        ),
        256,
    )

    return df.groupBy(*BATCH_KEY).agg(
        F.sort_array(F.collect_set(key_signature)).alias("child_keys"),
        F.sort_array(F.collect_set(payload_signature)).alias("child_payloads"),
        F.count("*").alias("child_count"),
    )


def compare_children(headers, children, table):
    keys = list(INVOICE_KEY)

    empty = F.array().cast("array<string>")

    signatures = child_signatures(children, table)

    batches = (
        headers.select(*BATCH_KEY)
        .distinct()
        .join(signatures, BATCH_KEY, "left")
        .withColumn(
            "child_keys",
            F.coalesce("child_keys", empty),
        )
        .withColumn(
            "child_payloads",
            F.coalesce("child_payloads", empty),
        )
        .fillna({"child_count": 0})
        .withColumn(
            "batch_order",
            F.element_at(
                F.create_map(
                    *(
                        expression
                        for batch, priority in BRONZE_BATCH_PRIORITY.items()
                        for expression in (F.lit(batch), F.lit(priority))
                    )
                ),
                F.col("_lote"),
            ),
        )
    )

    previous = batches.alias("previous")
    current = batches.alias("current")

    pairs = previous.join(current, keys, "inner").filter(
        F.col("previous.batch_order") < F.col("current.batch_order")
    )

    return pairs.select(
        *keys,
        F.col("previous._lote").alias("previous_batch"),
        F.col("current._lote").alias("current_batch"),
        F.col("previous.child_count").alias("previous_count"),
        F.col("current.child_count").alias("current_count"),
        F.size(
            F.array_except(
                F.col("current.child_keys"),
                F.col("previous.child_keys"),
            )
        ).alias("added_keys"),
        F.size(
            F.array_except(
                F.col("previous.child_keys"),
                F.col("current.child_keys"),
            )
        ).alias("removed_keys"),
        (F.col("previous.child_payloads") == F.col("current.child_payloads")).alias(
            "same_payload"
        ),
    )


def compare_invoice_batches(consolidated):
    headers = consolidated["reconciliation_by_batch"]

    return {
        "details": compare_children(
            headers,
            consolidated["detail_candidates"]["candidates"],
            "detalle_factura",
        ),
        "payments": compare_children(
            headers,
            consolidated["payment_candidates"]["candidates"],
            "pago_factura",
        ),
    }


def summarize_comparison(comparison):
    return comparison.groupBy(
        "previous_batch",
        "current_batch",
    ).agg(
        F.count("*").alias("compared_families"),
        F.sum(F.when(F.col("same_payload"), 1).otherwise(0)).alias(
            "unchanged_families"
        ),
        F.sum(F.when(~F.col("same_payload"), 1).otherwise(0)).alias("changed_families"),
        F.sum(F.when(F.col("added_keys") > 0, 1).otherwise(0)).alias(
            "families_with_added_keys"
        ),
        F.sum(F.when(F.col("removed_keys") > 0, 1).otherwise(0)).alias(
            "families_with_removed_keys"
        ),
    )
