-- Issue ids are allocated from this sequence so a deleted id is not reused.
-- Existing iss-NNN values are not rewritten. The sequence starts after the
-- highest stored id, or at 1 when no numeric issue id exists yet.
-- Later inserts of an explicit id are caught up by allocation, which only
-- moves this sequence forward.

CREATE SEQUENCE application.issue_id_seq AS integer;

SELECT setval(
    'application.issue_id_seq',
    GREATEST(
        1,
        COALESCE(
            (
                SELECT MAX(CAST(substring(id FROM 5) AS integer))
                FROM application.issues
                WHERE id ~ '^iss-[0-9]+$'
            ),
            1
        )
    ),
    COALESCE(
        (
            SELECT true
            FROM application.issues
            WHERE id ~ '^iss-[0-9]+$'
            LIMIT 1
        ),
        false
    )
);
