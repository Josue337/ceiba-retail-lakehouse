-- Called with an open transaction and the 016 rows loaded into baseline.
DO $$
DECLARE
    missing bigint;
    unexpected bigint;
BEGIN
    SELECT count(*) INTO missing FROM (
        SELECT * FROM baseline EXCEPT ALL SELECT * FROM dw_product_monthly.monthly
    ) differences;
    SELECT count(*) INTO unexpected FROM (
        SELECT * FROM dw_product_monthly.monthly EXCEPT ALL SELECT * FROM baseline
    ) differences;
    IF missing <> 0 OR unexpected <> 0 THEN
        RAISE EXCEPTION '016 vs 017 missing %, unexpected %', missing, unexpected;
    END IF;
    RAISE NOTICE '016 vs 017: missing=%, unexpected=%, rows=%',
        missing, unexpected, (SELECT count(*) FROM baseline);
    IF (SELECT count(*) FROM pg_trigger
        WHERE tgfoid='dw_product_monthly.record_change()'::regprocedure AND tgenabled='O') <> 24
       OR has_schema_privilege('ceiba_api', 'dw_product_monthly', 'USAGE')
       OR has_table_privilege('ceiba_etl', 'dw_product_monthly.monthly', 'SELECT')
       OR has_table_privilege('ceiba_etl', 'dw_product_monthly.current', 'UPDATE')
       OR NOT has_function_privilege('ceiba_etl',
           'dw_product_monthly.refresh_generation(bigint,text)', 'EXECUTE')
       OR has_function_privilege('ceiba_api',
           'dw_product_monthly.refresh_generation(bigint,text)', 'EXECUTE') THEN
        RAISE EXCEPTION 'Permissions or trigger regression';
    END IF;
    RAISE NOTICE 'Permissions and 24 enabled triggers verified';
END
$$;

SELECT source_fingerprint AS g1_fingerprint FROM dw.etl_gold_current WHERE singleton \gset
CREATE TEMP TABLE refresh_results(result jsonb);
GRANT INSERT ON refresh_results TO ceiba_etl;
SET LOCAL ROLE ceiba_etl;
INSERT INTO refresh_results SELECT dw_product_monthly.refresh_generation(1, :'g1_fingerprint');
RESET ROLE;
DO $$
DECLARE
    fingerprint text := (SELECT source_fingerprint FROM dw.etl_gold_current);
BEGIN
    IF (SELECT result FROM refresh_results) IS DISTINCT FROM
        jsonb_build_object('status','already_current','generation',1,'months_rebuilt',0,
            'rows',(SELECT count(*) FROM baseline)) THEN
        RAISE EXCEPTION 'Invalid idempotent return';
    END IF;
    BEGIN
        PERFORM dw_product_monthly.refresh_generation(1, repeat('f',64));
        RAISE EXCEPTION 'Wrong fingerprint accepted';
    EXCEPTION WHEN no_data_found THEN NULL;
    END;
    BEGIN
        UPDATE dw_product_monthly.current SET aggregate_rows=aggregate_rows+1;
        PERFORM dw_product_monthly.refresh_generation(1, fingerprint);
        RAISE EXCEPTION 'Inconsistent metadata accepted';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM <> 'Current aggregate metadata is inconsistent' THEN RAISE; END IF;
    END;
    BEGIN
        UPDATE dw_product_monthly.dirty SET months=ARRAY[DATE '2025-01-01'];
        PERFORM dw_product_monthly.refresh_generation(1, fingerprint);
        RAISE EXCEPTION 'Dirty generation accepted';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM <> 'Warehouse changed without advancing its generation' THEN RAISE; END IF;
    END;
    BEGIN
        UPDATE dw.etl_gold_current SET receipt_owner='00000000000040008000000000000017';
        PERFORM dw_product_monthly.refresh_generation(1, fingerprint);
        RAISE EXCEPTION 'Missing receipt accepted';
    EXCEPTION WHEN no_data_found THEN NULL;
    END;
    RAISE NOTICE 'Idempotence and incompatible states verified';
END
$$;

CREATE TEMP TABLE g1_state AS
SELECT (SELECT to_jsonb(t) FROM dw_product_monthly.current t) AS monthly_current,
       (SELECT to_jsonb(t) FROM dw_product_monthly.dirty t) AS dirty,
       (SELECT to_jsonb(t) FROM dw.etl_gold_current t) AS gold_current,
       (SELECT jsonb_agg(to_jsonb(t) ORDER BY t.execution_id) FROM dw.etl_publicaciones t) AS receipts,
       (SELECT to_jsonb(t) FROM dw.fact_ventas t
        WHERE venta_id = (SELECT min(venta_id) FROM dw.fact_ventas WHERE venta_id>0)) AS corrected;
CREATE TEMP TABLE g1_rows AS SELECT *, xmin::text AS row_xmin FROM dw_product_monthly.monthly;

CREATE FUNCTION pg_temp.fail_monthly_017() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.month >= DATE '2025-04-01' THEN
        IF (SELECT count(*) FROM dw_product_monthly.monthly
            WHERE month < DATE '2025-04-01' AND grain=7) <> 3
           OR (SELECT generation FROM dw_product_monthly.current) <> 1
           OR (SELECT generation FROM dw.etl_gold_current) <> 2 THEN
            RAISE EXCEPTION 'Unexpected state at injection point';
        END IF;
        RAISE EXCEPTION USING ERRCODE='P0170',
            MESSAGE='Injected failure after three months and before monthly CURRENT';
    END IF;
    RETURN NEW;
END
$$;

SAVEPOINT before_publication;
