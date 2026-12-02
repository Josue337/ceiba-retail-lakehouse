"""Silver execution and verification of synthetic local publications."""

import hashlib
import json
import re
from pathlib import Path

from pipelines.common.manifest import reject_duplicate_keys, reject_nonfinite
from pipelines.common.publication_identity import publication_fingerprint, require_hex
from pipelines.silver.contracts import (
    CATALOG_TABLES,
    CONTRACTS,
    FAMILY_TABLES,
    INVOICE_KEY,
)
from pipelines.silver.writer import file_digest, write_local_outputs

INVENTORY = {
    "operational": set(CONTRACTS),
    "catalogs": CATALOG_TABLES,
}


def validate_candidates(spark, candidates, authorization):
    from pipelines.silver.output_validation import validate_operational_outputs
    from pipelines.silver.quarantine import validate_quarantine

    if (
        not isinstance(authorization, dict)
        or set(authorization) != {"schema_version", "stage", "keys"}
        or authorization["schema_version"] != "1.0.0"
        or authorization["stage"] != "silver-quarantine-authorization"
        or not isinstance(authorization["keys"], list)
    ):
        raise ValueError("Invalid Silver quarantine authorization")

    keys = []
    for entry in authorization["keys"]:
        if (
            not isinstance(entry, dict)
            or set(entry) != set(INVOICE_KEY)
            or any(
                not isinstance(entry[name], str) or not entry[name].strip()
                for name in INVOICE_KEY[:2]
            )
            or type(entry["numero"]) is not int
            or not -(2**63) <= entry["numero"] < 2**63
        ):
            raise ValueError("Invalid quarantine business key")
        keys.append(tuple(entry[name] for name in INVOICE_KEY))

    authorized = spark.createDataFrame(
        keys, "cod_tienda string, prefijo string, numero long"
    )
    quarantine = validate_quarantine(candidates, authorized)
    return validate_operational_outputs(candidates), quarantine


def canonical_json(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def publish_local(spark, candidates, authorization, destination, control):
    """Publish synthetic data using the same lease and commit order as Silver."""
    if not isinstance(authorization, dict) or authorization.get("keys") != []:
        raise ValueError("Synthetic publication requires zero exclusions")
    if control.stage != "silver":
        raise ValueError("Expected Silver control")
    claim = control.claim()
    if claim["status"] != "CLAIMED":
        return claim

    token = claim["fencing_token"]
    root = Path(destination) / control.owner
    try:
        outputs, quarantine = validate_candidates(spark, candidates, authorization)
        control.renew(token)
        report = write_local_outputs(spark, outputs, root)
        body = canonical_json(
            {
                "schema_version": "1.0.0",
                "stage": "silver-local",
                "execution_id": control.owner,
                "identity": control.identity,
                "generation": control.identity["expected_generation"] + 1,
                "fingerprint": control.fingerprint,
                "quarantine": quarantine,
                "tables": report["tables"],
                "total_rows": report["total_rows"],
            }
        )
        with (root / "_published.json").open("xb") as stream:
            stream.write(body)
        digest = hashlib.sha256(body).hexdigest()
        reference = {
            "manifest_key": f"silver/runs/execution_id={control.owner}/_published.json",
            "manifest_version_id": digest,
            "manifest_sha256": digest,
        }
        verify_local_inventory(root, reference)
    except Exception:
        control.fail(token, retryable=True)
        raise

    # Completion may have committed even if its acknowledgement is lost.
    current = control.complete(token, reference)
    return {"status": "PUBLISHED", "current": current, "root": root}


def verify_local_inventory(root, reference):
    root = Path(root).resolve()
    manifest_path = root / "_published.json"
    if manifest_path.is_symlink():
        raise ValueError("Invalid Silver manifest path")
    body = manifest_path.read_bytes()
    digest = hashlib.sha256(body).hexdigest()
    if (
        digest != reference["manifest_sha256"]
        or digest != reference["manifest_version_id"]
    ):
        raise ValueError("Silver manifest checksum mismatch")
    manifest = json.loads(
        body,
        object_pairs_hook=reject_duplicate_keys,
        parse_constant=reject_nonfinite,
    )
    execution = require_hex(manifest["execution_id"], 32, "Silver execution")
    if (
        manifest["schema_version"] != "1.0.0"
        or manifest["stage"] != "silver-local"
        or manifest["identity"].get("stage") != "silver"
        or manifest["fingerprint"] != publication_fingerprint(manifest["identity"])
        or manifest["generation"] != manifest["identity"]["expected_generation"] + 1
        or reference["manifest_key"]
        != f"silver/runs/execution_id={execution}/_published.json"
        or manifest["quarantine"]["family_count"] != 0
    ):
        raise ValueError("Invalid Silver publication metadata")

    expected_tables = {
        (group, table) for group, tables in INVENTORY.items() for table in tables
    }
    seen_tables = set()
    expected_files = set()
    for table in manifest["tables"]:
        identity = (table["group"], table["table"])
        folder = "/".join(identity)
        if (
            identity not in expected_tables
            or identity in seen_tables
            or table["path"] != folder
            or type(table["rows"]) is not int
            or table["rows"] < 0
            or not table["objects"]
        ):
            raise ValueError("Invalid Silver table inventory")
        seen_tables.add(identity)
        for entry in table["objects"]:
            path = entry["path"]
            if (
                not re.fullmatch(rf"{re.escape(folder)}/[A-Za-z0-9_.-]+\.parquet", path)
                or path in expected_files
            ):
                raise ValueError("Invalid Silver object path")
            file = root / path
            if (
                file.resolve() != file
                or file.stat().st_size != entry["size_bytes"]
                or file_digest(file) != entry["sha256"]
            ):
                raise ValueError("Silver object checksum mismatch")
            expected_files.add(path)

    if seen_tables != expected_tables or manifest["total_rows"] != sum(
        table["rows"] for table in manifest["tables"]
    ):
        raise ValueError("Incomplete Silver manifest")
    if {str(p.relative_to(root)) for p in root.rglob("*.parquet")} != expected_files:
        raise ValueError("Silver object inventory mismatch")
    return manifest


def read_current(silver_store):
    """Read the current Silver publication and matching transaction record."""
    current = silver_store.read("CURRENT")["CURRENT"]
    if current is None:
        raise ValueError("No current Silver publication")
    run_id = f"RUN#{current['fingerprint']}"
    snapshot = silver_store.read("CURRENT", run_id)
    run = snapshot[run_id]
    reference = current["output_manifest"]
    if (
        snapshot["CURRENT"] != current
        or run is None
        or run["status"] != "PUBLISHED"
        or run["output_manifest"] != reference
        or run["fingerprint"] != current["fingerprint"]
        or run["generation"] != current["generation"]
    ):
        raise ValueError("Silver publication is not committed")

    return current, run


def read_local_publication(spark, root, silver_store):
    current, run = read_current(silver_store)
    root = Path(root).resolve()
    manifest = verify_local_inventory(root, current["output_manifest"])
    if (
        manifest["fingerprint"] != current["fingerprint"]
        or manifest["identity"] != run["identity"]
        or manifest["generation"] != current["generation"]
        or manifest["execution_id"] != run["owner_token"]
    ):
        raise ValueError("Silver control identity mismatch")

    tables = {group: {} for group in INVENTORY}
    for table in manifest["tables"]:
        paths = [(root / entry["path"]).as_uri() for entry in table["objects"]]
        frame = spark.read.parquet(*paths)
        if [(f.name, f.dataType.jsonValue()) for f in frame.schema] != [
            (f["name"], f["type"]) for f in table["schema"]["fields"]
        ] or frame.count() != table["rows"]:
            raise ValueError("Silver Parquet schema or count mismatch")
        tables[table["group"]][table["table"]] = frame

    return manifest, gold_inputs(tables)


def gold_inputs(tables):
    operational = tables["operational"]
    return {
        "final_family_tables": {name: operational[name] for name in FAMILY_TABLES},
        "clean_non_family_tables": {
            name: df for name, df in operational.items() if name not in FAMILY_TABLES
        },
        "catalogs": tables["catalogs"],
    }
