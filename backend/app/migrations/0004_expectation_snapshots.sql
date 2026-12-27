-- Expectation snapshots for records that passed target-format validation.
-- Existing run rows are not updated or deleted. transformed means transformation
-- finished and loading has not started.

ALTER TABLE application.runs
    DROP CONSTRAINT runs_status_known;

ALTER TABLE application.runs
    ADD CONSTRAINT runs_status_known CHECK (
        status IN (
            'created',
            'readiness-blocked',
            'ready-to-migrate',
            'transformed',
            'migrated',
            'failed'
        )
    );

ALTER TABLE application.runs
    ADD CONSTRAINT runs_transformed_awaiting_load CHECK (
        status <> 'transformed'
        OR (
            blocked_at_load = 0
            AND loaded = 0
            AND readiness_rejected + transformation_rejected <= records_read
        )
    );

CREATE TABLE application.expectation_snapshots (
    run_id text PRIMARY KEY REFERENCES application.runs (id) ON DELETE CASCADE,
    profile_id text NOT NULL,
    profile_version text NOT NULL,
    engine_version text NOT NULL,
    content_hash text NOT NULL,
    record_count integer NOT NULL,
    CONSTRAINT expectation_snapshots_versions CHECK (
        profile_id <> ''
        AND profile_version <> ''
        AND engine_version <> ''
    ),
    CONSTRAINT expectation_snapshots_hash_shape CHECK (
        content_hash ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT expectation_snapshots_count CHECK (record_count >= 0)
);

CREATE TABLE application.expectation_records (
    run_id text NOT NULL REFERENCES application.expectation_snapshots (run_id) ON DELETE CASCADE,
    position integer NOT NULL,
    record_number integer NOT NULL,
    source_line integer NOT NULL,
    values jsonb NOT NULL,
    PRIMARY KEY (run_id, position),
    UNIQUE (run_id, record_number),
    CONSTRAINT expectation_records_position CHECK (position >= 0),
    CONSTRAINT expectation_records_identity CHECK (
        record_number >= 1 AND source_line >= 1
    )
);

COMMENT ON TABLE application.expectation_snapshots IS
    'Immutable expectation for one run. The loader and verifier read this snapshot. They do not rebuild it.';

COMMENT ON TABLE application.expectation_records IS
    'Valid transformed records in record-number order. values keeps target-field order and null optional fields.';

CREATE RULE expectation_snapshots_no_update AS
    ON UPDATE TO application.expectation_snapshots
    DO INSTEAD NOTHING;

CREATE RULE expectation_snapshots_no_delete AS
    ON DELETE TO application.expectation_snapshots
    DO INSTEAD NOTHING;

CREATE RULE expectation_records_no_update AS
    ON UPDATE TO application.expectation_records
    DO INSTEAD NOTHING;

CREATE RULE expectation_records_no_delete AS
    ON DELETE TO application.expectation_records
    DO INSTEAD NOTHING;
