-- Append-only audit history, and a stored flag that separates a current
-- verification finding from one kept after it is no longer reported.
-- Existing issue text, resolutions, and notes are not rewritten.
-- issue_id is not a foreign key, so removing an obsolete verification issue
-- leaves the events that name it.

ALTER TABLE application.issues
    ADD COLUMN verification_current boolean;

UPDATE application.issues
SET verification_current = (
    strpos(
        explanation,
        'The latest verification no longer reports this discrepancy.'
    ) = 0
)
WHERE phase = 'verification';

ALTER TABLE application.issues
    ADD CONSTRAINT issues_verification_current CHECK (
        (
            phase = 'verification'
            AND verification_current IS NOT NULL
        )
        OR (
            phase <> 'verification'
            AND verification_current IS NULL
        )
    );

COMMENT ON COLUMN application.issues.verification_current IS
    'True when the latest verification still reports this finding. False when the finding is kept only because a resolution or a note was recorded. Null for every other phase.';

CREATE TABLE application.audit_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    occurred_at timestamptz NOT NULL,
    event_type text NOT NULL,
    run_id text NOT NULL,
    issue_id text,
    summary text NOT NULL,
    previous_values jsonb,
    new_values jsonb,
    CONSTRAINT audit_events_type_known CHECK (
        event_type IN (
            'run_created',
            'readiness_completed',
            'migration_completed',
            'verification_attempted',
            'resolution_changed'
        )
    ),
    CONSTRAINT audit_events_summary_present CHECK (summary <> ''),
    CONSTRAINT audit_events_resolution_names_issue CHECK (
        event_type <> 'resolution_changed'
        OR issue_id IS NOT NULL
    )
);

CREATE INDEX audit_events_run_id_idx ON application.audit_events (run_id, id);

COMMENT ON TABLE application.audit_events IS
    'Append-only history of run creation, readiness, migration, verification, and resolution changes. No user identity is stored. Removing an issue does not remove these rows.';

COMMENT ON SCHEMA application IS
    'Runs, issues, verification attempts, ingested source records, expectation snapshots, and the append-only audit log.';

CREATE RULE audit_events_no_update AS
    ON UPDATE TO application.audit_events
    DO INSTEAD NOTHING;

CREATE RULE audit_events_no_delete AS
    ON DELETE TO application.audit_events
    DO INSTEAD NOTHING;
