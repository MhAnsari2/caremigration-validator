ALTER TABLE application.issues
    ADD COLUMN record_number integer,
    ADD COLUMN source_line integer;

ALTER TABLE application.issues
    ADD CONSTRAINT issues_record_provenance CHECK (
        (
            record_number IS NULL
            AND source_line IS NULL
        )
        OR (
            record_number >= 1
            AND source_line >= 1
        )
    );

COMMENT ON COLUMN application.issues.record_number IS
    'Stored source record number when the pipeline recorded one. Null when a finding only names a business key.';

COMMENT ON COLUMN application.issues.source_line IS
    'Stored source line for record_number. A business key is not used as this number.';
