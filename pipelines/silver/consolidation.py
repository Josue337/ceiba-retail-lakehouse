"""Consolidate historical and incremental Bronze candidates."""

from pipelines.silver.child_deduplication import (
    deduplicate_children_by_batch,
)
from pipelines.silver.contracts import (
    CONTRACTS,
    INCREMENTAL_TABLES_BY_BATCH,
)
from pipelines.silver.deduplication import deduplicate
from pipelines.silver.family_quality import (
    family_issues,
    split_by_family_issues,
    summarize_family_issues,
)
from pipelines.silver.invoice_family import (
    analyze_invoice_families,
)
from pipelines.silver.reconciliation import (
    reconcile_invoice_batches,
)
from pipelines.silver.validation import normalize_ingestion

FAMILY_TABLES = frozenset({"factura", "detalle_factura", "pago_factura"})

CATALOG_TABLES = frozenset({"divipola_geografia", "festivos_colombia", "metas_venta"})


def validate_sources(tables, expected, label):
    if set(tables) != set(expected):
        raise ValueError(f"Incomplete or unexpected sources: {label}")


def consolidate_operational(historical, lote_01, lote_02, *, lote_03=None):
    validate_sources(historical, CONTRACTS, "historical")
    batches = {"01": lote_01, "02": lote_02}
    if lote_03 is not None:
        batches["03"] = lote_03
    for batch, sources in batches.items():
        validate_sources(sources, INCREMENTAL_TABLES_BY_BATCH[batch], batch)

    combined = {}

    for table in sorted(CONTRACTS):
        df = normalize_ingestion(historical[table], table, source_batch="historical")

        for batch, sources in batches.items():
            if table in sources:
                incremental = normalize_ingestion(
                    sources[table], table, source_batch=batch
                )

                df = df.unionByName(incremental)

        combined[table] = df

    return combined


def analyze_consolidated(
    combined, *, september_masters=False, retain_family_frame=None
):
    validate_sources(combined, CONTRACTS, "consolidated")

    clean = {}
    audit = {}

    masters = set(CONTRACTS) - FAMILY_TABLES - {"tienda"}
    for table in ("tienda", *sorted(masters)):
        result = deduplicate(
            combined[table], table, september_masters=september_masters
        )

        clean[table] = result["clean"]

        audit[table] = {
            name: frame for name, frame in result.items() if name != "clean"
        }

    invoices = combined["factura"]
    details = combined["detalle_factura"]
    payments = combined["pago_factura"]

    diagnostics = analyze_invoice_families(invoices, details, payments)

    issues = family_issues(diagnostics)
    if retain_family_frame is not None:
        retain_family_frame(issues)

    review = {}
    eligible = {}

    for table in sorted(FAMILY_TABLES):
        separated = split_by_family_issues(combined[table], issues)

        review[table] = separated["requires_review"]

        eligible[table] = separated["without_detected_issues"]

    parent_result = deduplicate(eligible["factura"], "factura")

    detail_result = deduplicate_children_by_batch(
        eligible["detalle_factura"], "detalle_factura"
    )

    payment_result = deduplicate_children_by_batch(
        eligible["pago_factura"], "pago_factura"
    )

    # Preserve one identical header per family and batch
    # for monetary diagnostics, not final publication.
    headers_by_batch = eligible["factura"].dropDuplicates(
        ["cod_tienda", "prefijo", "numero", "_lote"]
    )

    reconciliation = reconcile_invoice_batches(
        headers_by_batch,
        detail_result["candidates"],
        payment_result["candidates"],
    )

    return {
        "clean_non_family_tables": clean,
        "non_family_audit": audit,
        "invoice_candidates": parent_result,
        "detail_candidates": detail_result,
        "payment_candidates": payment_result,
        "family_diagnostics": diagnostics,
        "family_issues": issues,
        "family_issue_summary": summarize_family_issues(issues),
        "family_review": review,
        "reconciliation_by_batch": reconciliation,
        "family_publication_ready": False,
    }


def consolidate(
    historical, lote_01, lote_02, catalogs, *, lote_03=None, retain_family_frame=None
):
    validate_sources(catalogs, CATALOG_TABLES, "catalogs")

    combined = consolidate_operational(historical, lote_01, lote_02, lote_03=lote_03)

    result = analyze_consolidated(
        combined,
        september_masters=lote_03 is not None,
        retain_family_frame=retain_family_frame,
    )

    result["catalogs_pending_normalization"] = catalogs
    result["september_included"] = lote_03 is not None

    return result
