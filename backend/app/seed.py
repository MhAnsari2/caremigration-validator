"""Synthetic fixture initialization.

The first time a database is prepared, the canned runs and issues are inserted.
Later startups see the seed marker and leave every row alone, including analyst
edits and runs created after installation.
"""

from app.destination import clear_destinations
from app.fixtures import ISSUES, RUNS
from app.repository import repository

SEED_KEY = "synthetic-fixtures-v1"


def seed_fixtures_if_needed() -> bool:
    """Insert synthetic fixtures once. Returns True only on the inserting call."""
    with repository.transaction() as conn:
        inserted = conn.execute(
            """
            INSERT INTO application.seed_state (seed_key)
            VALUES (%s)
            ON CONFLICT (seed_key) DO NOTHING
            RETURNING seed_key
            """,
            (SEED_KEY,),
        ).fetchone()
        if inserted is None:
            return False
        for run in RUNS:
            repository.insert_run(conn, run)
        for issue in ISSUES:
            repository.insert_issue(conn, issue)
        repository.advance_issue_id_sequence(conn)
        return True


def reset_to_fixtures() -> None:
    """Replace stored runs and issues with the synthetic fixtures.

    Used by tests. Truncates runs and the rows that belong to them, including
    expectation snapshots. Ordinary DELETE and UPDATE of a snapshot are
    refused by the database, so this helper does not use those statements.
    Does not clear the seed marker, so an API process that starts afterwards
    still skips initialization. Also removes simulated destination rows so a
    reused run id cannot collide with an earlier test. That removal is not a
    product reload.
    """
    with repository.transaction() as conn:
        clear_destinations(conn)
        # The audit table refuses ordinary DELETE. Test reset truncates it.
        conn.execute("TRUNCATE application.audit_events RESTART IDENTITY")
        conn.execute(
            "TRUNCATE application.configuration_revisions, "
            "application.migration_configurations CASCADE"
        )
        conn.execute("TRUNCATE application.runs CASCADE")
        for run in RUNS:
            repository.insert_run(conn, run)
        for issue in ISSUES:
            repository.insert_issue(conn, issue)
        repository.advance_issue_id_sequence(conn)
