\set ON_ERROR_STOP on

SELECT
    clock_timestamp() AS measured_at,
    pg_database_size(
        current_database()
    ) AS database_bytes,
    pg_current_wal_lsn() AS wal_lsn,
    COALESCE(
        (
            SELECT SUM(size)
            FROM pg_ls_waldir()
        ),
        0
    ) AS wal_directory_bytes,
    COALESCE(
        (
            SELECT SUM(size)
            FROM pg_ls_tmpdir()
        ),
        0
    ) AS temporary_directory_bytes;

\watch 1
