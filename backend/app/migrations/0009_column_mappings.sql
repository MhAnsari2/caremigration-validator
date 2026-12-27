-- Store the original header text and the exact reviewed column mapping.
-- Both stay null for a strict profile ingest and for runs stored before this.

ALTER TABLE application.source_batches
    ADD COLUMN original_headers jsonb;

ALTER TABLE application.source_batches
    ADD COLUMN column_mapping jsonb;

COMMENT ON COLUMN application.source_batches.original_headers IS
    'Header cells as parsed, including surrounding spaces. Null when this run has no stored original header text.';

COMMENT ON COLUMN application.source_batches.column_mapping IS
    'Exact reviewed source-to-destination mapping. Null when the run used the strict profile columns.';
