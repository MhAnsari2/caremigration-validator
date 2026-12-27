-- External CSV comparison is stored apart from internal PostgreSQL verification.
-- A failed attempt does not rewrite an earlier completed attempt.
-- Existing verification issues, resolutions, notes, and snapshots are not rewritten
-- by this migration.

ALTER TABLE application.issues
    DROP CONSTRAINT issues_phase_known;

ALTER TABLE application.issues
    ADD CONSTRAINT issues_phase_known CHECK (
        phase IN (
            'readiness',
            'transformation',
            'loading',
            'verification',
            'external-comparison'
        )
    );

ALTER TABLE application.issues
    DROP CONSTRAINT issues_phase_columns;

ALTER TABLE application.issues
    ADD CONSTRAINT issues_phase_columns CHECK (
        (
            phase = 'readiness'
            AND source_value IS NOT NULL
            AND output_constraint IS NULL
            AND database_constraint IS NULL
            AND attempted_value IS NULL
            AND finding IS NULL
            AND expected_value IS NULL
            AND found_value IS NULL
        )
        OR (
            phase = 'transformation'
            AND source_value IS NOT NULL
            AND output_constraint IS NOT NULL
            AND database_constraint IS NULL
            AND attempted_value IS NULL
            AND finding IS NULL
            AND expected_value IS NULL
            AND found_value IS NULL
        )
        OR (
            phase = 'loading'
            AND source_value IS NULL
            AND output_constraint IS NULL
            AND database_constraint IS NOT NULL
            AND attempted_value IS NOT NULL
            AND finding IS NULL
            AND expected_value IS NULL
            AND found_value IS NULL
        )
        OR (
            phase = 'verification'
            AND source_value IS NULL
            AND output_constraint IS NULL
            AND database_constraint IS NULL
            AND attempted_value IS NULL
            AND finding IS NOT NULL
            AND expected_value IS NOT NULL
            AND found_value IS NOT NULL
        )
        OR (
            phase = 'external-comparison'
            AND source_value IS NULL
            AND output_constraint IS NULL
            AND database_constraint IS NULL
            AND attempted_value IS NULL
            AND finding IS NOT NULL
            AND expected_value IS NOT NULL
            AND found_value IS NOT NULL
        )
    );

ALTER TABLE application.issues
    DROP CONSTRAINT issues_verification_current;

ALTER TABLE application.issues
    ADD CONSTRAINT issues_verification_current CHECK (
        (
            phase IN ('verification', 'external-comparison')
            AND verification_current IS NOT NULL
        )
        OR (
            phase NOT IN ('verification', 'external-comparison')
            AND verification_current IS NULL
        )
    );

COMMENT ON COLUMN application.issues.verification_current IS
    'True when the latest comparison of this phase still reports the finding. False when the finding is kept only because a resolution or a note was recorded. Null for readiness, transformation, and loading.';

CREATE TABLE application.external_comparison_attempts (
    run_id text NOT NULL REFERENCES application.runs (id) ON DELETE CASCADE,
    position integer NOT NULL CHECK (position >= 0),
    attempted_at timestamptz NOT NULL,
    outcome text NOT NULL,
    summary text NOT NULL,
    file_name text NOT NULL,
    byte_size bigint NOT NULL CHECK (byte_size >= 0),
    content_hash text NOT NULL,
    mapping_hash text NOT NULL,
    representation jsonb NOT NULL,
    snapshot_content_hash text,
    profile_id text NOT NULL,
    profile_version text NOT NULL,
    key_field text NOT NULL,
    comparison_source text NOT NULL,
    expected_records integer,
    target_records_found integer,
    matching integer,
    missing integer,
    unexpected integer,
    changed integer,
    PRIMARY KEY (run_id, position),
    CONSTRAINT external_comparison_outcome_known CHECK (
        outcome IN ('passed', 'issues-found', 'verification-failed')
    ),
    CONSTRAINT external_comparison_source_known CHECK (
        comparison_source = 'external-csv'
    ),
    CONSTRAINT external_comparison_hashes CHECK (
        content_hash ~ '^[0-9a-f]{64}$'
        AND mapping_hash ~ '^[0-9a-f]{64}$'
        AND (
            snapshot_content_hash IS NULL
            OR snapshot_content_hash ~ '^[0-9a-f]{64}$'
        )
    ),
    CONSTRAINT external_comparison_file_name CHECK (file_name <> ''),
    CONSTRAINT external_comparison_summary CHECK (summary <> ''),
    CONSTRAINT external_comparison_metrics_together CHECK (
        (
            expected_records IS NULL
            AND target_records_found IS NULL
            AND matching IS NULL
            AND missing IS NULL
            AND unexpected IS NULL
            AND changed IS NULL
        )
        OR (
            expected_records IS NOT NULL
            AND target_records_found IS NOT NULL
            AND matching IS NOT NULL
            AND missing IS NOT NULL
            AND unexpected IS NOT NULL
            AND changed IS NOT NULL
            AND expected_records >= 0
            AND target_records_found >= 0
            AND matching >= 0
            AND missing >= 0
            AND unexpected >= 0
            AND changed >= 0
        )
    ),
    CONSTRAINT external_comparison_failure_keeps_metrics_empty CHECK (
        (
            outcome = 'verification-failed'
            AND expected_records IS NULL
        )
        OR (
            outcome IN ('passed', 'issues-found')
            AND expected_records IS NOT NULL
        )
    )
);

COMMENT ON TABLE application.external_comparison_attempts IS
    'Append-only external CSV comparisons against the stored expectation snapshot. Distinct from internal PostgreSQL verification. A failed row does not replace an earlier completed row.';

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
            'revised_run_created',
            'external_comparison_attempted'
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
                'revised_run_created',
                'external_comparison_attempted'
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
    'Append-only history of run creation, readiness, migration, internal verification, external comparison, resolution changes, configuration revisions, and source corrections. No user identity is stored.';
