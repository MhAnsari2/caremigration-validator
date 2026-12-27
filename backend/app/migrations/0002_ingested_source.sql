-- Persist ingested source records and the profile version used for each run.
-- Statements are split on semicolons. Do not put a semicolon inside a string.

ALTER TABLE application.runs
    ADD COLUMN profile_version text;

UPDATE application.runs
SET profile_version = 'v1'
WHERE profile_version IS NULL;

ALTER TABLE application.runs
    ALTER COLUMN profile_version SET NOT NULL;

ALTER TABLE application.runs
    ADD CONSTRAINT runs_profile_version_present CHECK (profile_version <> '');

ALTER TABLE application.runs
    ADD CONSTRAINT runs_created_is_ingestion_only CHECK (
        status <> 'created'
        OR (
            records_read >= 1
            AND readiness_rejected = 0
            AND transformation_rejected = 0
            AND blocked_at_load = 0
            AND loaded = 0
        )
    );

CREATE TABLE application.source_batches (
    run_id text PRIMARY KEY REFERENCES application.runs (id) ON DELETE CASCADE,
    profile_id text NOT NULL,
    profile_version text NOT NULL,
    byte_size integer NOT NULL,
    record_count integer NOT NULL,
    headers jsonb NOT NULL,
    CONSTRAINT source_batches_version_present CHECK (profile_version <> ''),
    CONSTRAINT source_batches_counts CHECK (byte_size >= 0 AND record_count >= 1)
);

CREATE TABLE application.source_records (
    run_id text NOT NULL REFERENCES application.runs (id) ON DELETE CASCADE,
    record_number integer NOT NULL,
    source_line integer NOT NULL,
    fields jsonb NOT NULL,
    PRIMARY KEY (run_id, record_number),
    CONSTRAINT source_records_position CHECK (record_number >= 1 AND source_line >= 1)
);

COMMENT ON TABLE application.source_batches IS
    'One ingested source file per run, including the profile version used to parse it.';

COMMENT ON TABLE application.source_records IS
    'Neutral source records in file order. Values are the original CSV text. Readiness has not judged them.';
