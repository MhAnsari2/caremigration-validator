"""Audit event text. No database and no API."""

from app.audit import (
    MIGRATION_COMPLETED,
    READINESS_COMPLETED,
    RESOLUTION_CHANGED,
    RUN_CREATED,
    VERIFICATION_ATTEMPTED,
    migration_completed,
    readiness_completed,
    resolution_changed,
    run_created,
    verification_attempted,
)


def test_events_name_the_change_and_not_a_person() -> None:
    created = run_created(
        occurred_at="2026-12-03T15:04:05Z",
        run_id="run-9",
        name="Morning rehearsal",
        source_file_name="legacy.csv",
        profile_id="profile-patient-v1",
        profile_version="v1",
        engine_version="0.1.0",
    )
    assert created.event_type == RUN_CREATED
    assert created.previous_values is None
    assert created.new_values is not None
    assert created.new_values["source_file_name"] == "legacy.csv"
    assert "user" not in created.summary.lower()
    assert "analyst" not in created.summary.lower()

    readiness = readiness_completed(
        occurred_at="2026-12-03T15:04:05Z",
        run_id="run-9",
        status="ready-to-migrate",
        records_read=3,
        readiness_rejected=1,
    )
    assert readiness.event_type == READINESS_COMPLETED
    assert readiness.new_values is not None
    assert readiness.new_values["records_eligible"] == 2

    migrated = migration_completed(
        occurred_at="2026-12-03T15:05:00Z",
        run_id="run-9",
        previous_status="ready-to-migrate",
        new_status="migrated",
        previous_counts={
            "records_read": 3,
            "readiness_rejected": 1,
            "transformation_rejected": 0,
            "blocked_at_load": 0,
            "loaded": 0,
        },
        new_counts={
            "records_read": 3,
            "readiness_rejected": 1,
            "transformation_rejected": 1,
            "blocked_at_load": 0,
            "loaded": 1,
        },
    )
    assert migrated.event_type == MIGRATION_COMPLETED
    assert migrated.previous_values is not None
    assert migrated.new_values is not None
    assert migrated.previous_values["loaded"] == 0
    assert migrated.new_values["loaded"] == 1

    verified = verification_attempted(
        occurred_at="2026-12-03T15:06:00Z",
        run_id="run-9",
        previous_status="not-run",
        outcome="passed",
        summary="1 expected record all present and unchanged.",
        counts={
            "expected_records": 1,
            "target_records_found": 1,
            "matching": 1,
            "missing": 0,
            "unexpected": 0,
            "changed": 0,
        },
        removed_issue_ids=("iss-4",),
        historical_issue_ids=("iss-5",),
    )
    assert verified.event_type == VERIFICATION_ATTEMPTED
    assert verified.new_values is not None
    assert verified.new_values["removed_issue_ids"] == ["iss-4"]
    assert verified.new_values["historical_issue_ids"] == ["iss-5"]
    assert "iss-4" in verified.summary
    assert "iss-5" in verified.summary

    failed = verification_attempted(
        occurred_at="2026-12-03T15:07:00Z",
        run_id="run-9",
        previous_status="passed",
        outcome="verification-failed",
        summary="The destination could not be read.",
        counts=None,
        removed_issue_ids=(),
        historical_issue_ids=(),
    )
    assert failed.new_values is not None
    assert "expected_records" not in failed.new_values

    changed = resolution_changed(
        occurred_at="2026-12-03T15:08:00Z",
        run_id="run-9",
        issue_id="iss-5",
        record_key="PAT-5",
        previous_resolution="unreviewed",
        previous_note="",
        new_resolution="accepted",
        new_note="Signed off.",
    )
    assert changed.event_type == RESOLUTION_CHANGED
    assert changed.issue_id == "iss-5"
    assert changed.previous_values == {"resolution": "unreviewed", "note": ""}
    assert changed.new_values == {"resolution": "accepted", "note": "Signed off."}
    assert "Unreviewed" in changed.summary
    assert "Accepted" in changed.summary
