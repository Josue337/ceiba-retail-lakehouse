# Silver and Gold Publication Control

Status: Proposed contract. Deployment disabled.

## DynamoDB tables

- ceiba-retail-lakehouse-dev-silver-control
- ceiba-retail-lakehouse-dev-gold-control

Both tables use:

- Partition key: pipeline_id (String).
- Sort key: record_id (String).
- Billing: PAY_PER_REQUEST.
- No secondary indexes.
- No TTL.

The existing Landing and Bronze tables remain unchanged.

## Record types

All records use pipeline_id = ceiba-retail.

### LOCK

- owner_token
- lease_until
- fencing_token
- active_fingerprint

The fencing token increases on every successful claim.
The LOCK record must never be deleted during normal release.

### RUN#fingerprint

- fingerprint
- identity
- status
- attempt
- owner_token
- fencing_token
- expected_generation
- expected_predecessor
- output_manifest
- warehouse_receipt (Gold only)

### CURRENT

- generation
- fingerprint
- output_manifest
- published_at
- warehouse_receipt (Gold only)

CURRENT identifies the last successful publication.
Failed executions must not modify CURRENT.

## Execution states

- IN_PROGRESS
- PUBLISHED
- FAILED_RETRYABLE
- BLOCKED

## Claim outcomes

- CLAIMED
- ALREADY_PUBLISHED
- BUSY
- REJECTED_STALE
- BLOCKED

## Identity

Publication identity includes:

- Stage.
- Source bucket and expected owner.
- Exact input manifest key, version and SHA-256.
- Artifact revision.
- Contract version.
- Expected predecessor fingerprint and generation.

Gold additionally includes:

- HMAC secret identifier and version.
- Timestamp interpretation.
- Warehouse model version.

The input manifest must transitively bind all authorized
source references and authorization documents.

Execution IDs and lease owner tokens are excluded from
the fingerprint.

Canonical JSON and SHA-256 determine the fingerprint.

## Lease and fencing

Lease duration: 3600 seconds.
Renewal interval: 300 seconds.

Claim operations must atomically verify CURRENT,
update LOCK and create or update RUN.

Renewal requires matching owner and fencing token.

A worker that loses its lease must stop publication.

Fencing tokens must remain monotonic across releases.

DynamoDB conditional transactions must protect against
concurrent claims and stale workers.

## Publication

Silver writes to an isolated attempt prefix.

Published output references include exact object versions
and SHA-256 digests.

Silver publication atomically updates RUN and CURRENT
and releases LOCK using DynamoDB transactions.

Historical retries must not replace newer publications.

A failed run must leave the previous CURRENT unchanged.

An empty CURRENT is valid only during explicitly
authorized bootstrap.

Expected predecessor information must come from
trusted orchestration or authorization metadata.

## Gold recovery

PostgreSQL is authoritative for committed warehouse data.

Gold requires a durable PostgreSQL publication pointer
and receipt committed in the same transaction as data.

The warehouse transaction must verify predecessor,
generation and fencing ownership.

A DynamoDB lease alone cannot fence PostgreSQL writes.

After PostgreSQL commit, DynamoDB publication may be
finalized using the matching durable warehouse receipt.

If PostgreSQL commit succeeds but DynamoDB fails,
recovery must reconcile the receipt before allowing
another warehouse publication.

A retry must not repeat a committed warehouse mutation.

If publication identity or predecessor cannot be
established, recovery must fail closed.

There is no distributed atomic transaction between
PostgreSQL and DynamoDB.

## Required tests

- Concurrent claims.
- Lease expiry and recovery.
- Monotonic fencing.
- Lost ownership.
- Current publication replay.
- Historical publication rejection.
- Retryable and blocked failures.
- Failed execution preserves CURRENT.
- Ambiguous DynamoDB transaction response.
- PostgreSQL rollback.
- PostgreSQL commit followed by DynamoDB failure.
- Recovery without duplicate warehouse mutations.

## Restrictions

No infrastructure creation is authorized by this document.
No remote migrations or warehouse publications.
No batch 03 processing.
Deployment remains disabled until integration validation
and project lead approval.
