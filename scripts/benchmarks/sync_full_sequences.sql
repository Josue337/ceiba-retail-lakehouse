\set ON_ERROR_STOP on
\timing on

DO $$
DECLARE
    item record;
    sequence_name text;
    max_id bigint;
    sequence_limit bigint;
BEGIN
    IF current_database() <> 'ceiba_dw_benchmark' THEN
        RAISE EXCEPTION 'Benchmark database required';
    END IF;

    FOR item IN
        SELECT
            table_schema,
            table_name,
            column_name
        FROM information_schema.columns
        WHERE table_schema IN (
            'bench_full_original',
            'bench_full_optimized'
        )
          AND is_identity = 'YES'
        ORDER BY table_schema, table_name
    LOOP
        sequence_name := pg_get_serial_sequence(
            format(
                '%I.%I',
                item.table_schema,
                item.table_name
            ),
            item.column_name
        );

        IF sequence_name IS NULL THEN
            RAISE EXCEPTION 'Identity sequence missing';
        END IF;

        EXECUTE format(
            'SELECT max(%I) FROM %I.%I',
            item.column_name,
            item.table_schema,
            item.table_name
        ) INTO max_id;

        SELECT seqmax INTO sequence_limit
        FROM pg_sequence
        WHERE seqrelid = sequence_name::regclass;

        IF max_id IS NULL OR max_id >= sequence_limit THEN
            RAISE EXCEPTION
                'Invalid sequence state: %',
                sequence_name;
        END IF;

        PERFORM setval(
            sequence_name::regclass,
            max_id,
            true
        );

        RAISE NOTICE
            '%.%: current=%, next=%, limit=%',
            item.table_schema,
            item.table_name,
            max_id,
            max_id + 1,
            sequence_limit;
    END LOOP;
END
$$;
