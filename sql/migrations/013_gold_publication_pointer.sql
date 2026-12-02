BEGIN;

CREATE TABLE dw.etl_gold_current (
    singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    generation BIGINT NOT NULL CHECK (generation > 0),
    silver_generation BIGINT NOT NULL CHECK (silver_generation > 0),
    silver_fingerprint VARCHAR(64) NOT NULL CHECK (silver_fingerprint ~ '^[0-9a-f]{64}$'),
    source_fingerprint VARCHAR(64) NOT NULL REFERENCES dw.etl_publicaciones(source_fingerprint),
    receipt_owner VARCHAR(32) NOT NULL CHECK (receipt_owner ~ '^[0-9a-f]{32}$'),
    manifest_reference JSONB NOT NULL,
    manifest_body JSONB NOT NULL
);

REVOKE ALL ON dw.etl_gold_current FROM PUBLIC;

COMMIT;
