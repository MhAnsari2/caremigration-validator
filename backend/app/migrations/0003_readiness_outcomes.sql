-- Record which ingested records passed source-readiness checks.
-- Existing rows are not updated or deleted. A Stage 7 created run keeps
-- readiness_eligible NULL, which means readiness has not judged it.

ALTER TABLE application.source_records
    ADD COLUMN readiness_eligible boolean;

COMMENT ON COLUMN application.source_records.readiness_eligible IS
    'NULL when readiness has not judged the record. Stage 7 created runs keep NULL and are not backfilled. true means eligible for later transformation. false means the record was rejected at readiness.';

COMMENT ON TABLE application.source_records IS
    'Neutral source records in file order. Values are the original CSV text. readiness_eligible records the Stage 8 judgment when this run was checked.';

ALTER TABLE application.runs
    DROP CONSTRAINT runs_ready_has_not_loaded;

ALTER TABLE application.runs
    ADD CONSTRAINT runs_ready_has_not_loaded CHECK (
        status <> 'ready-to-migrate'
        OR (
            transformation_rejected = 0
            AND blocked_at_load = 0
            AND loaded = 0
            AND readiness_rejected < records_read
        )
    );
