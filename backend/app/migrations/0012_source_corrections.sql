-- Explicit source-correction drafts and immutable revised inputs.
-- A draft is the current proposal. Applying it inserts a revised input and a
-- new run. Original source records, mappings, configuration revisions,
-- completed runs, and expectation snapshots are not updated by these tables.
-- Test reset truncates runs, which cascades to these rows. That bypasses the
-- immutability rules below.

CREATE SEQUENCE application.revised_input_id_seq START WITH 1001;

CREATE TABLE application.revised_inputs (
    id text PRIMARY KEY,
    source_run_id text NOT NULL REFERENCES application.runs (id),
    revised_run_id text NOT NULL UNIQUE REFERENCES application.runs (id),
    generation integer NOT NULL,
    content_hash text NOT NULL,
    created_at timestamptz NOT NULL,
    CONSTRAINT revised_inputs_id_shape CHECK (id ~ '^rin-[0-9]+$'),
    CONSTRAINT revised_inputs_generation CHECK (generation >= 1),
    CONSTRAINT revised_inputs_hash_shape CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT revised_inputs_generation_once UNIQUE (source_run_id, generation)
);

CREATE INDEX revised_inputs_source_run_idx
    ON application.revised_inputs (source_run_id, generation);

COMMENT ON TABLE application.revised_inputs IS
    'Immutable revised input created from one correction version. The new run is linked. The source run is not modified.';

COMMENT ON COLUMN application.revised_inputs.content_hash IS
    'SHA-256 of the canonical revised records and the corrections that produced them.';

CREATE TABLE application.revised_input_corrections (
    revised_input_id text NOT NULL REFERENCES application.revised_inputs (id),
    record_number integer NOT NULL,
    source_line integer NOT NULL,
    field_name text NOT NULL,
    original_value text NOT NULL,
    corrected_value text NOT NULL,
    reason text NOT NULL,
    PRIMARY KEY (revised_input_id, record_number, field_name),
    CONSTRAINT revised_input_corrections_position CHECK (
        record_number >= 1 AND source_line >= 1
    ),
    CONSTRAINT revised_input_corrections_reason CHECK (
        reason = btrim(reason)
        AND char_length(reason) BETWEEN 1 AND 500
    ),
    CONSTRAINT revised_input_corrections_changed CHECK (corrected_value <> original_value)
);

COMMENT ON TABLE application.revised_input_corrections IS
    'Field corrections frozen on a revised input: original value, corrected value, source position, and reason.';

CREATE RULE revised_inputs_no_update AS
    ON UPDATE TO application.revised_inputs
    DO INSTEAD NOTHING;

CREATE RULE revised_inputs_no_delete AS
    ON DELETE TO application.revised_inputs
    DO INSTEAD NOTHING;

CREATE RULE revised_input_corrections_no_update AS
    ON UPDATE TO application.revised_input_corrections
    DO INSTEAD NOTHING;

CREATE RULE revised_input_corrections_no_delete AS
    ON DELETE TO application.revised_input_corrections
    DO INSTEAD NOTHING;

CREATE TABLE application.source_correction_drafts (
    run_id text PRIMARY KEY REFERENCES application.runs (id) ON DELETE CASCADE,
    generation integer NOT NULL,
    updated_at timestamptz NOT NULL,
    CONSTRAINT source_correction_drafts_generation CHECK (generation >= 1)
);

COMMENT ON TABLE application.source_correction_drafts IS
    'Current source-correction proposal for one run. Saving replaces this row. It does not change source records or create a migration.';

CREATE TABLE application.source_correction_items (
    run_id text NOT NULL REFERENCES application.source_correction_drafts (run_id) ON DELETE CASCADE,
    record_number integer NOT NULL,
    source_line integer NOT NULL,
    field_name text NOT NULL,
    original_value text NOT NULL,
    corrected_value text NOT NULL,
    reason text NOT NULL,
    PRIMARY KEY (run_id, record_number, field_name),
    CONSTRAINT source_correction_items_position CHECK (
        record_number >= 1 AND source_line >= 1
    ),
    CONSTRAINT source_correction_items_reason CHECK (
        reason = btrim(reason)
        AND char_length(reason) BETWEEN 1 AND 500
    ),
    CONSTRAINT source_correction_items_changed CHECK (corrected_value <> original_value)
);

COMMENT ON TABLE application.source_correction_items IS
    'Cells in the current correction draft. A review note is not stored here.';

ALTER TABLE application.runs
    ADD COLUMN revised_from_run_id text,
    ADD COLUMN revised_input_id text;

ALTER TABLE application.runs
    ADD CONSTRAINT runs_revised_from_fk
    FOREIGN KEY (revised_from_run_id) REFERENCES application.runs (id);

ALTER TABLE application.runs
    ADD CONSTRAINT runs_revised_input_fk
    FOREIGN KEY (revised_input_id) REFERENCES application.revised_inputs (id);

ALTER TABLE application.runs
    ADD CONSTRAINT runs_revised_input_unique UNIQUE (revised_input_id);

ALTER TABLE application.runs
    ADD CONSTRAINT runs_revision_link CHECK (
        (
            revised_from_run_id IS NULL
            AND revised_input_id IS NULL
        )
        OR (
            revised_from_run_id IS NOT NULL
            AND revised_input_id IS NOT NULL
        )
    );

ALTER TABLE application.runs
    ADD CONSTRAINT runs_not_own_revision CHECK (
        revised_from_run_id IS DISTINCT FROM id
    );

COMMENT ON COLUMN application.runs.revised_from_run_id IS
    'Source run whose records were copied and corrected. Null when this run was not created from a correction.';

COMMENT ON COLUMN application.runs.revised_input_id IS
    'Immutable revised input used for this run. Null when this run was not created from a correction.';

ALTER TABLE application.audit_events
    DROP CONSTRAINT audit_events_type_known;

ALTER TABLE application.audit_events
    ADD CONSTRAINT audit_events_type_known CHECK (
        event_type IN (
            'run_created',
            'readiness_completed',
            'migration_completed',
            'verification_attempted',
            'resolution_changed',
            'configuration_created',
            'configuration_revised',
            'correction_draft_saved',
            'revised_run_created'
        )
    );

ALTER TABLE application.audit_events
    DROP CONSTRAINT audit_events_subject;

ALTER TABLE application.audit_events
    ADD CONSTRAINT audit_events_subject CHECK (
        (
            event_type IN (
                'run_created',
                'readiness_completed',
                'migration_completed',
                'verification_attempted',
                'resolution_changed',
                'correction_draft_saved',
                'revised_run_created'
            )
            AND run_id IS NOT NULL
            AND configuration_id IS NULL
            AND revision_id IS NULL
        )
        OR (
            event_type IN ('configuration_created', 'configuration_revised')
            AND run_id IS NULL
            AND configuration_id IS NOT NULL
            AND revision_id IS NOT NULL
        )
    );

COMMENT ON TABLE application.audit_events IS
    'Append-only history of run creation, readiness, migration, verification, resolution changes, configuration revisions, and source corrections. No user identity is stored.';
