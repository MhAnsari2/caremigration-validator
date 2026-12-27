-- Named migration configurations and their immutable revisions.
-- A revision is inserted once. Updating or deleting it is refused.
-- Historical runs keep a null configuration reference.
-- Test reset truncates these tables; that bypasses the row trigger.

CREATE SEQUENCE application.configuration_id_seq START WITH 1001;

CREATE SEQUENCE application.revision_id_seq START WITH 1001;

CREATE TABLE application.migration_configurations (
    id text PRIMARY KEY,
    created_at timestamptz NOT NULL,
    CONSTRAINT migration_configurations_id_shape CHECK (id ~ '^cfg-[0-9]+$')
);

COMMENT ON TABLE application.migration_configurations IS
    'Stable identity of a named migration configuration. The name and the rules live on revisions.';

CREATE TABLE application.configuration_revisions (
    id text PRIMARY KEY,
    configuration_id text NOT NULL REFERENCES application.migration_configurations (id),
    revision_number integer NOT NULL,
    name text NOT NULL,
    created_at timestamptz NOT NULL,
    content_hash text NOT NULL,
    profile_id text NOT NULL,
    profile_version text NOT NULL,
    source_headers jsonb NOT NULL,
    original_headers jsonb NOT NULL,
    document jsonb NOT NULL,
    parent_revision_id text REFERENCES application.configuration_revisions (id),
    copied_from_revision_id text REFERENCES application.configuration_revisions (id),
    CONSTRAINT configuration_revisions_id_shape CHECK (id ~ '^rev-[0-9]+$'),
    CONSTRAINT configuration_revisions_number_positive CHECK (revision_number >= 1),
    CONSTRAINT configuration_revisions_number_unique UNIQUE (configuration_id, revision_number),
    CONSTRAINT configuration_revisions_name_present CHECK (
        name = btrim(name)
        AND length(name) BETWEEN 1 AND 120
    ),
    CONSTRAINT configuration_revisions_hash_shape CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT configuration_revisions_profile_present CHECK (
        profile_id <> ''
        AND profile_version <> ''
    )
);

CREATE INDEX configuration_revisions_configuration_idx
    ON application.configuration_revisions (configuration_id, revision_number);

COMMENT ON TABLE application.configuration_revisions IS
    'Immutable configuration revisions. Each row freezes the name, source requirements, mapping, and destination profile. A later edit inserts a new row.';

COMMENT ON COLUMN application.configuration_revisions.content_hash IS
    'SHA-256 of the canonical configuration document: profile identity, source requirements, field mappings, and ignored columns. The display name is not part of the hash.';

COMMENT ON COLUMN application.configuration_revisions.source_headers IS
    'Stripped source column names the mapping was confirmed against, in file order.';

COMMENT ON COLUMN application.configuration_revisions.original_headers IS
    'Header cells as recorded for that confirmation, including surrounding spaces, aligned with source_headers.';

COMMENT ON COLUMN application.configuration_revisions.document IS
    'Reviewed column mapping in the same shape stored on a mapped run. It does not include the source-requirement lists.';

-- The migration runner splits on semicolons, so these rules do not use a
-- function body. An UPDATE or DELETE is discarded and the stored row stays.
CREATE RULE configuration_revisions_no_update AS
    ON UPDATE TO application.configuration_revisions
    DO INSTEAD NOTHING;

CREATE RULE configuration_revisions_no_delete AS
    ON DELETE TO application.configuration_revisions
    DO INSTEAD NOTHING;

CREATE RULE migration_configurations_no_update AS
    ON UPDATE TO application.migration_configurations
    DO INSTEAD NOTHING;

CREATE RULE migration_configurations_no_delete AS
    ON DELETE TO application.migration_configurations
    DO INSTEAD NOTHING;

ALTER TABLE application.source_batches
    ADD COLUMN configuration_id text,
    ADD COLUMN configuration_revision_id text,
    ADD COLUMN configuration_content_hash text;

ALTER TABLE application.source_batches
    ADD CONSTRAINT source_batches_configuration_fk
    FOREIGN KEY (configuration_id)
    REFERENCES application.migration_configurations (id);

ALTER TABLE application.source_batches
    ADD CONSTRAINT source_batches_configuration_revision_fk
    FOREIGN KEY (configuration_revision_id)
    REFERENCES application.configuration_revisions (id);

ALTER TABLE application.source_batches
    ADD CONSTRAINT source_batches_configuration_complete CHECK (
        (
            configuration_id IS NULL
            AND configuration_revision_id IS NULL
            AND configuration_content_hash IS NULL
        )
        OR (
            configuration_id IS NOT NULL
            AND configuration_revision_id IS NOT NULL
            AND configuration_content_hash IS NOT NULL
            AND column_mapping IS NOT NULL
        )
    );

ALTER TABLE application.source_batches
    ADD CONSTRAINT source_batches_configuration_hash_shape CHECK (
        configuration_content_hash IS NULL
        OR configuration_content_hash ~ '^[0-9a-f]{64}$'
    );

COMMENT ON COLUMN application.source_batches.configuration_revision_id IS
    'Exact configuration revision confirmed for this run. Null when the run did not use a saved configuration.';

CREATE INDEX source_batches_configuration_revision_idx
    ON application.source_batches (configuration_revision_id);

ALTER TABLE application.audit_events
    ALTER COLUMN run_id DROP NOT NULL;

ALTER TABLE application.audit_events
    ADD COLUMN configuration_id text,
    ADD COLUMN revision_id text;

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
            'configuration_revised'
        )
    );

ALTER TABLE application.audit_events
    ADD CONSTRAINT audit_events_subject CHECK (
        (
            event_type IN (
                'run_created',
                'readiness_completed',
                'migration_completed',
                'verification_attempted',
                'resolution_changed'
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

CREATE INDEX audit_events_configuration_idx
    ON application.audit_events (configuration_id, id);

COMMENT ON TABLE application.audit_events IS
    'Append-only history of run creation, readiness, migration, verification, resolution changes, and configuration revisions. No user identity is stored.';
