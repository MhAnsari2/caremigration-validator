-- External comparison attempts are append-only, matching the audit log and
-- other immutable records. A direct update or delete changes nothing.
-- A later comparison inserts a new row. Inserts stay allowed.

CREATE RULE external_comparison_attempts_no_update AS
    ON UPDATE TO application.external_comparison_attempts
    DO INSTEAD NOTHING;

CREATE RULE external_comparison_attempts_no_delete AS
    ON DELETE TO application.external_comparison_attempts
    DO INSTEAD NOTHING;
