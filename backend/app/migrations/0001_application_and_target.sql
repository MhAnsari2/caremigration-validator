-- Application data and the empty simulated-target schema.
-- Statements are split on semicolons by the migration runner. Do not put a
-- semicolon inside a string literal or a function body in this file.

CREATE SCHEMA IF NOT EXISTS application;

CREATE SCHEMA IF NOT EXISTS target;

COMMENT ON SCHEMA application IS
    'Runs, issues, and verification attempts owned by this application.';

COMMENT ON SCHEMA target IS
    'Simulated destination schema. Stage 6 creates it empty. The patient table is defined with the versioned profile, and only the loader may write it.';

CREATE TABLE application.runs (
    id text PRIMARY KEY,
    name text NOT NULL,
    status text NOT NULL,
    created_at timestamptz NOT NULL,
    source_file_name text,
    profile_id text NOT NULL,
    engine_version text NOT NULL,
    records_read integer NOT NULL,
    readiness_rejected integer NOT NULL,
    transformation_rejected integer NOT NULL,
    blocked_at_load integer NOT NULL,
    loaded integer NOT NULL,
    verification_status text NOT NULL,
    expected_records integer,
    target_records_found integer,
    matching integer,
    missing integer,
    unexpected integer,
    changed integer,
    error_message text,
    verification_error text,
    CONSTRAINT runs_status_known CHECK (
        status IN (
            'created',
            'readiness-blocked',
            'ready-to-migrate',
            'migrated',
            'failed'
        )
    ),
    CONSTRAINT runs_verification_status_known CHECK (
        verification_status IN (
            'not-run',
            'passed',
            'issues-found',
            'verification-failed'
        )
    ),
    CONSTRAINT runs_counts_non_negative CHECK (
        records_read >= 0
        AND readiness_rejected >= 0
        AND transformation_rejected >= 0
        AND blocked_at_load >= 0
        AND loaded >= 0
    ),
    CONSTRAINT runs_migrated_count_invariant CHECK (
        status <> 'migrated'
        OR records_read = (
            readiness_rejected + transformation_rejected + blocked_at_load + loaded
        )
    ),
    CONSTRAINT runs_readiness_blocked_counts CHECK (
        status <> 'readiness-blocked'
        OR (
            records_read = readiness_rejected
            AND transformation_rejected = 0
            AND blocked_at_load = 0
            AND loaded = 0
        )
    ),
    CONSTRAINT runs_failed_has_no_counts CHECK (
        status <> 'failed'
        OR (
            records_read = 0
            AND readiness_rejected = 0
            AND transformation_rejected = 0
            AND blocked_at_load = 0
            AND loaded = 0
        )
    ),
    CONSTRAINT runs_ready_has_not_loaded CHECK (
        status <> 'ready-to-migrate'
        OR (
            transformation_rejected = 0
            AND blocked_at_load = 0
            AND loaded = 0
            AND readiness_rejected <= records_read
        )
    ),
    CONSTRAINT runs_verification_metrics_together CHECK (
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
        )
    )
);

CREATE TABLE application.verification_attempts (
    run_id text NOT NULL REFERENCES application.runs (id) ON DELETE CASCADE,
    position integer NOT NULL CHECK (position >= 0),
    attempted_at timestamptz NOT NULL,
    outcome text NOT NULL,
    summary text NOT NULL,
    PRIMARY KEY (run_id, position),
    CONSTRAINT verification_attempts_outcome_known CHECK (
        outcome IN (
            'not-run',
            'passed',
            'issues-found',
            'verification-failed'
        )
    )
);

CREATE TABLE application.issues (
    id text PRIMARY KEY,
    run_id text NOT NULL REFERENCES application.runs (id) ON DELETE CASCADE,
    phase text NOT NULL,
    record_key text NOT NULL,
    check_id text NOT NULL,
    check_name text NOT NULL,
    explanation text NOT NULL,
    severity text NOT NULL,
    resolution text NOT NULL,
    note text NOT NULL,
    field text NOT NULL,
    source_value text,
    output_constraint text,
    database_constraint text,
    attempted_value text,
    finding text,
    expected_value text,
    found_value text,
    CONSTRAINT issues_phase_known CHECK (
        phase IN ('readiness', 'transformation', 'loading', 'verification')
    ),
    CONSTRAINT issues_severity_known CHECK (severity IN ('high', 'medium', 'low')),
    CONSTRAINT issues_resolution_known CHECK (
        resolution IN (
            'unreviewed',
            'confirmed-defect',
            'false-positive',
            'accepted'
        )
    ),
    CONSTRAINT issues_finding_known CHECK (
        finding IS NULL OR finding IN ('missing', 'unexpected', 'changed')
    ),
    CONSTRAINT issues_phase_columns CHECK (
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
    )
);

CREATE INDEX issues_run_id_idx ON application.issues (run_id);

CREATE TABLE application.seed_state (
    seed_key text PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE application.seed_state IS
    'Records that synthetic fixtures were inserted. Startup does not seed again, so analyst edits and new runs survive a restart.';
