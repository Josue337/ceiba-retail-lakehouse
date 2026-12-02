# Warehouse storage benchmark

## Purpose

Evaluate physical storage optimization and incremental loading
without changing business information or financial precision.

## Baseline

- Source revision: 89a529cfc51970014e66c797b3d818f21d05faf6
- PostgreSQL 17.12
- Local Docker on WSL
- PostgreSQL container: 2 CPUs, 2 GiB memory
- Synthetic data only
- Eight dimensions and four fact tables

## Safety requirements

Run exclusively in an isolated local environment.

The benchmark database must be named ceiba_dw_benchmark
and contain the dimensional schema dw from the baseline revision.

The original experiment used a local database cloned from
ceiba_dw. A reproduction should use a fresh, isolated database
with the same dimensional schema.

Do not run against Neon or production databases.

Do not access official batch 03.

The preparation scripts require fresh benchmark schemas.
Do not rerun them over existing benchmark schemas.

Only one benchmark writer should run at a time.

## Integrity verification

From the repository root:

    sha256sum -c scripts/benchmarks/SHA256SUMS

## Full model execution order

Use psql with ON_ERROR_STOP enabled.

Example invocation from the repository root:

    sudo docker exec -i ceiba-dw-test \
      psql -U ceiba_admin -d ceiba_dw_benchmark \
      < scripts/benchmarks/prepare_full_model.sql

Execute the following steps in order:

1. prepare_full_model.sql
2. Start monitor_full_model.sql in a separate connection.
3. load_full_dimensions.sql with target_schema=bench_full_optimized.
4. load_storage.sql with target_schema=bench_full_optimized
   and optimized=true.
5. Stop the monitor and preserve its output.
6. Restart the monitor in a separate connection.
7. load_full_dimensions.sql with target_schema=bench_full_original.
8. load_storage.sql with target_schema=bench_full_original
   and optimized=false.
9. Stop the monitor and preserve its output.
10. compare_full_storage.sql
11. compare_full_structure.sql
12. validate_full_equivalence.sql
13. validate_full_financial.sql
14. sync_full_sequences.sql
15. Restart the monitor.
16. load_full_incremental.sql
17. Stop the monitor and preserve its output.
18. incremental_snapshot.sql
19. Replay load_full_incremental.sql in a new connection.
20. Repeat incremental_snapshot.sql and compare the outputs.
21. validate_full_stale.sql
22. Repeat incremental_snapshot.sql and compare the outputs.

Pass psql variables using -v name=value.

For example:

    sudo docker exec -i ceiba-dw-test \
      psql -U ceiba_admin -d ceiba_dw_benchmark \
      -v target_schema=bench_full_optimized \
      -v optimized=true \
      < scripts/benchmarks/load_storage.sql

Use only the benchmark schema names documented above.

The sequence synchronization script is intended for freshly
loaded benchmark schemas without concurrent writers.
Sequence changes are not transactional.

## Preliminary experiments

The following scripts belong to the earlier four-table benchmark:

- prepare_storage.sql
- compare_storage.sql
- compare_structure.sql
- monitor_storage.sql
- validate_equivalence.sql
- test_incremental.sql
- test_rollback.sql

They are retained for traceability and are not prerequisites
for the full-model execution.

## Results

| Metric | Result |
|---|---:|
| Initial rows per model | 4,290,642 |
| Original storage | 690.97 MiB |
| Optimized storage | 567.12 MiB |
| Storage reduction | 17.92% |
| Storage saved | 123.85 MiB |
| Equivalent tables | 12/12 |
| Row differences | 0 |
| New incremental rows | 234,600 |
| Updated invoices | 100 |
| Incremental wall time | 12 seconds |
| Incremental sampled peak | 595.70 MiB |
| Final optimized rows | 4,525,242 |
| Replay business rows affected | 0 |
| Stale versions accepted | 0 |

Both models retain 12 primary keys, 11 foreign keys and
12 unique constraints.

The optimized model adds a 32-byte hash length constraint.

## Limitations

- Synthetic data and simplified financial distributions.
- Generated SQL inserts rather than production COPY.
- Initial dimensions and facts use separate transactions.
- Local relation sizes are not Neon billing measurements.
- Sampled peaks may miss short-lived storage allocations.
- WAL and temporary measurements are not exclusively
  attributable to the benchmark.
- Replay can consume identity sequence values.
- Snapshot checks cover affected records only.
- Conflicting payloads with identical natural keys are not
  fully validated by the experimental incremental loader.
- Full-model rollback under injected failure remains pending.
- Production API equivalence remains pending.
- Distributed publication recovery remains pending.
- Exact physical sizes and timings may vary between runs.

The optimized schema is an experimental candidate.
This benchmark does not authorize production migration.

## Evidence

See ../../docs/evidence/full-warehouse-storage-benchmark.json.
