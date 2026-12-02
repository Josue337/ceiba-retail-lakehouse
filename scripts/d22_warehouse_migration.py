"""Produce the atomic D22 bootstrap from the reviewed Git revision."""

import argparse
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PRECHECK = """
DO $$
BEGIN
    IF current_database() <> 'ceiba_dw'
       OR NOT EXISTS (
           SELECT FROM pg_namespace
           WHERE nspname = 'dw' AND nspowner = (current_user::regrole)::oid
       )
       OR EXISTS (
           SELECT FROM pg_namespace n WHERE nspname IN ('dw', 'dw_staging')
             AND (EXISTS (SELECT FROM pg_class WHERE relnamespace = n.oid)
               OR EXISTS (SELECT FROM pg_proc WHERE pronamespace = n.oid)
               OR EXISTS (SELECT FROM pg_type WHERE typnamespace = n.oid))
       )
       OR EXISTS (SELECT FROM pg_namespace WHERE nspname = 'dw_staging') THEN
        RAISE EXCEPTION 'Expected ceiba_dw and an empty dw owned by the admin';
    END IF;
    IF (SELECT count(*) FROM pg_roles
        WHERE rolname IN ('ceiba_api', 'ceiba_etl') AND rolcanlogin
          AND NOT (rolsuper OR rolcreatedb OR rolcreaterole
                   OR rolreplication OR rolbypassrls)
    ) <> 2 OR EXISTS (
        SELECT FROM pg_auth_members
        WHERE member IN ('ceiba_api'::regrole, 'ceiba_etl'::regrole)
    ) THEN
        RAISE EXCEPTION 'D22 requires independent, unprivileged runtime login roles';
    END IF;
END
$$;
"""

RUNTIME_PRIVILEGES = """
-- Clear legacy owner defaults so new tables do not reopen the API.
ALTER DEFAULT PRIVILEGES REVOKE ALL ON TABLES FROM ceiba_api, ceiba_etl, PUBLIC;
ALTER DEFAULT PRIVILEGES REVOKE ALL ON SEQUENCES FROM ceiba_api, ceiba_etl, PUBLIC;
ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM ceiba_api, ceiba_etl, PUBLIC;
ALTER DEFAULT PRIVILEGES IN SCHEMA dw, dw_staging
    REVOKE ALL ON TABLES FROM ceiba_api, ceiba_etl, PUBLIC;
ALTER DEFAULT PRIVILEGES IN SCHEMA dw, dw_staging
    REVOKE ALL ON SEQUENCES FROM ceiba_api, ceiba_etl, PUBLIC;
ALTER DEFAULT PRIVILEGES IN SCHEMA dw, dw_staging
    REVOKE EXECUTE ON FUNCTIONS FROM ceiba_api, ceiba_etl, PUBLIC;

-- Both roles inherited TEMP from PUBLIC. Migration 014 grants it directly to ETL.
REVOKE TEMPORARY ON DATABASE ceiba_dw FROM PUBLIC, ceiba_api;

DO $$
DECLARE
    allowed regprocedure[] := ARRAY[
        'dw.sales_summary(date,date,text,text)'::regprocedure,
        'dw.sales_temporal(date,date,text,text)'::regprocedure,
        'dw.sales_geography(date,date,text,text)'::regprocedure,
        'dw.customer_analytics(date,date,text,text)'::regprocedure,
        'dw.product_analytics(date,date,text,text)'::regprocedure,
        'dw.payment_analytics(date,date,text,text)'::regprocedure,
        'dw.target_analytics(date,date,text,text)'::regprocedure,
        'dw.dashboard_filters()'::regprocedure,
        'dw.lakehouse_status()'::regprocedure
    ];
BEGIN
    IF NOT has_schema_privilege('ceiba_api', 'dw', 'USAGE')
       OR has_schema_privilege('ceiba_api', 'dw', 'CREATE')
       OR has_schema_privilege('ceiba_api', 'dw_staging', 'USAGE,CREATE')
       OR has_database_privilege('ceiba_api', current_database(), 'TEMP,CREATE')
       OR NOT has_database_privilege('ceiba_etl', current_database(), 'TEMP')
       OR has_schema_privilege('ceiba_etl', 'dw', 'CREATE')
       OR has_schema_privilege('ceiba_etl', 'dw_staging', 'CREATE')
       OR EXISTS (
           SELECT FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname IN ('dw', 'dw_staging') AND CASE
               WHEN c.relkind = 'S'
                   THEN has_sequence_privilege(
                       'ceiba_api', c.oid, 'USAGE,SELECT,UPDATE')
               WHEN c.relkind IN ('r','p','v','m','f')
                   THEN has_any_column_privilege(
                       'ceiba_api', c.oid, 'SELECT,INSERT,UPDATE,REFERENCES')
                     OR has_table_privilege(
                       'ceiba_api', c.oid, 'DELETE,TRUNCATE,TRIGGER,MAINTAIN')
               ELSE false
           END
       )
       OR EXISTS (
           SELECT FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
           WHERE n.nspname IN ('dw', 'dw_staging')
             AND (has_function_privilege('ceiba_api', p.oid, 'EXECUTE')
                      <> (p.oid = ANY(allowed))
                 OR ((p.oid = ANY(allowed)) AND NOT (
                     p.prosecdef AND p.provolatile = 's' AND
                     COALESCE(p.proconfig @>
                         ARRAY['search_path=pg_catalog, pg_temp']::text[], false)
                 )))
       ) THEN
        RAISE EXCEPTION 'D22 effective runtime privileges do not match the contract';
    END IF;
END
$$;
"""


def migration_body(revision, path):
    content = subprocess.check_output(
        ["git", "show", f"{revision}:{path}"], cwd=ROOT, text=True
    ).splitlines()
    # Strip only the reviewed standalone wrappers. The DO/function bodies stay intact.
    begin = content.index("BEGIN;")
    if any(line.strip() and not line.startswith("--") for line in content[:begin]):
        raise ValueError(f"Unexpected SQL before transaction in {path}")
    if content[-1] != "COMMIT;" or content.count("COMMIT;") != 1:
        raise ValueError(f"Unexpected transaction wrapper in {path}")
    return f"-- {path}\n" + "\n".join(content[begin + 1 : -1])


def render(sales_state):
    evidence = json.loads((ROOT / "docs/evidence/d22-release.json").read_text())
    revision = evidence["artifact_revision"]
    migrations = sorted((ROOT / "sql/migrations").glob("*.sql"))
    if [path.name[:3] for path in migrations] != [f"{n:03d}" for n in range(1, 15)]:
        raise ValueError("Expected precisely migrations 001–014")
    files = [path.relative_to(ROOT).as_posix() for path in migrations]
    files.insert(1, "sql/bootstrap/optimized_storage.sql")
    parts = [
        f"-- D22 {revision}.\n"
        "-- Run with psql -X -v ON_ERROR_STOP=1 --single-transaction -f.",
        PRECHECK,
        *(migration_body(revision, path) for path in files),
        RUNTIME_PRIVILEGES,
    ]
    if sales_state == "E":
        parts.append("INSERT INTO dw.estados_venta_aprobados (estado) VALUES ('E');")
    return "\n\n".join(parts) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approved-sales-state", choices=["E"])
    args = parser.parse_args()
    print(render(args.approved_sales_state), end="")
