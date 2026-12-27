-- A snapshot header and its records are inserted in one transaction.
-- A later insert sees a different transaction id and does nothing.
-- The stored content hash is left unchanged.

CREATE RULE expectation_records_no_append AS
    ON INSERT TO application.expectation_records
    WHERE (
        SELECT (snapshot.xmin::text)::bigint
        FROM application.expectation_snapshots AS snapshot
        WHERE snapshot.run_id = NEW.run_id
    ) IS DISTINCT FROM (txid_current() % 4294967296::bigint)
    DO INSTEAD NOTHING;
