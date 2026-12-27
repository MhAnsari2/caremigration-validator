"""Independent post-load verification against the stored snapshot."""

import json
import os
import subprocess
import sys
import threading
from datetime import date
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import operations, target_reader
from app.comparison import OBSOLETE_FINDING_SENTENCE
from app.db import get_pool
from app.destination import PATIENT_FIELDS
from app.expectation import ExpectationRecord, build_snapshot
from app.fixtures import ENGINE_VERSION, PATIENT_PROFILE
from app.profiles import patient_profile
from app.repository import repository
from app.target_reader import PATIENT_COLUMNS, TargetReadError
from samples import csv_upload, patient_csv, patient_row

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _create(client: TestClient, name: str, body: bytes) -> dict:
    response = client.post(
        "/api/runs",
        data={"name": name, "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=body),
    )
    assert response.status_code == 201
    return response.json()


def _migrate(client: TestClient, run_id: str) -> dict:
    response = client.post(f"/api/runs/{run_id}/migrate")
    assert response.status_code == 200
    return response.json()


def _verify(client: TestClient, run_id: str) -> dict:
    response = client.post(f"/api/runs/{run_id}/verify")
    assert response.status_code == 200
    return response.json()


def _pairs(**overrides: str | None) -> tuple[tuple[str, str | None], ...]:
    values = {
        "patient_ref": "PAT-1",
        "family_name": "Ng",
        "given_name": "Ada",
        "middle_name": None,
        "date_of_birth": "1984-03-02",
        "administrative_sex": "F",
        "postal_code": None,
        "city": "Example City",
        "phone_number": "000-000-0000",
    }
    values.update(overrides)
    return tuple((name, values[name]) for name in PATIENT_FIELDS)


def _record(number: int, **overrides: str | None) -> ExpectationRecord:
    return ExpectationRecord(
        record_number=number,
        source_line=number + 1,
        values=_pairs(**overrides),
    )


def _target_rows(run_id: str) -> list[dict]:
    with repository.transaction() as conn:
        return conn.execute(
            """
            SELECT migration_run_id, patient_ref, family_name, given_name, middle_name,
                   date_of_birth, administrative_sex, postal_code, city, phone_number
            FROM target.patients
            WHERE migration_run_id = %s
            ORDER BY patient_ref
            """,
            (run_id,),
        ).fetchall()


def _content_hash(run_id: str) -> str:
    with repository.transaction() as conn:
        row = conn.execute(
            """
            SELECT content_hash
            FROM application.expectation_snapshots
            WHERE run_id = %s
            """,
            (run_id,),
        ).fetchone()
    assert row is not None
    return row["content_hash"]


def _verification_issues(client: TestClient, run_id: str) -> list[dict]:
    body = client.get(
        f"/api/runs/{run_id}/issues", params={"phase": "verification"}
    ).json()
    assert body["total"] == len(body["items"])
    return body["items"]


def _store_transformed(run_id: str, records: tuple[ExpectationRecord, ...]) -> None:
    snapshot = build_snapshot(
        profile_id=PATIENT_PROFILE.id,
        profile_version=PATIENT_PROFILE.version,
        engine_version=ENGINE_VERSION,
        records=records,
    )
    with repository.transaction() as conn:
        repository.insert_expectation_snapshot(conn, run_id, snapshot)
        conn.execute(
            """
            UPDATE application.runs
            SET status = 'transformed',
                records_read = %s,
                readiness_rejected = 0,
                transformation_rejected = 0,
                blocked_at_load = 0,
                loaded = 0
            WHERE id = %s
            """,
            (len(records), run_id),
        )


def test_reader_columns_follow_the_target_contract() -> None:
    profile = patient_profile()
    assert PATIENT_COLUMNS == tuple(field.name for field in profile.target_fields)
    assert PATIENT_COLUMNS == PATIENT_FIELDS


def test_an_unchanged_destination_passes(client: TestClient) -> None:
    created = _create(client, "Verify clean", patient_csv(patient_row("PAT-7")))
    migrated = _migrate(client, created["id"])
    assert migrated["verification_mode"] == "independent"
    before_rows = _target_rows(created["id"])
    before_hash = _content_hash(created["id"])
    body = _verify(client, created["id"])
    assert body["verification_status"] == "passed"
    assert body["verification_error"] is None
    assert body["metrics"]["loaded"] == 1
    assert body["verification"] == {
        "expected_records": 1,
        "target_records_found": 1,
        "matching": 1,
        "missing": 0,
        "unexpected": 0,
        "changed": 0,
    }
    assert body["verification_attempts"][-1]["outcome"] == "passed"
    assert _verification_issues(client, created["id"]) == []
    assert _target_rows(created["id"]) == before_rows
    assert _content_hash(created["id"]) == before_hash


def test_deleting_a_destination_record_is_missing(client: TestClient) -> None:
    created = _create(
        client,
        "Verify missing",
        patient_csv(patient_row("PAT-A", family_name="Alpha"), patient_row("PAT-B")),
    )
    _migrate(client, created["id"])
    with repository.transaction() as conn:
        deleted = conn.execute(
            """
            DELETE FROM target.patients
            WHERE migration_run_id = %s AND patient_ref = 'PAT-A'
            """,
            (created["id"],),
        )
    assert deleted.rowcount == 1
    body = _verify(client, created["id"])
    assert body["verification_status"] == "issues-found"
    assert body["verification"]["missing"] == 1
    assert body["verification"]["matching"] == 1
    assert body["verification"]["expected_records"] == 2
    issues = _verification_issues(client, created["id"])
    assert len(issues) == 1
    assert issues[0]["finding"] == "missing"
    assert issues[0]["record_key"] == "PAT-A"
    assert issues[0]["expected_value"] == "PAT-A"
    assert issues[0]["found_value"] == "(absent)"
    assert "family_name=Alpha" in issues[0]["explanation"]


def test_modifying_a_destination_value_is_changed(client: TestClient) -> None:
    created = _create(client, "Verify changed", patient_csv(patient_row("PAT-7")))
    _migrate(client, created["id"])
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE target.patients
            SET family_name = 'Changed'
            WHERE migration_run_id = %s AND patient_ref = 'PAT-7'
            """,
            (created["id"],),
        )
    body = _verify(client, created["id"])
    assert body["verification"]["changed"] == 1
    assert body["verification"]["matching"] == 0
    issues = _verification_issues(client, created["id"])
    assert len(issues) == 1
    assert issues[0]["finding"] == "changed"
    assert issues[0]["field"] == "family_name"
    assert issues[0]["expected_value"] == "Northgate"
    assert issues[0]["found_value"] == "Changed"


def test_an_unexpected_destination_record_is_reported(client: TestClient) -> None:
    created = _create(client, "Verify extra", patient_csv(patient_row("PAT-7")))
    _migrate(client, created["id"])
    with repository.transaction() as conn:
        conn.execute(
            """
            INSERT INTO target.patients (
                migration_run_id, patient_ref, family_name, given_name, middle_name,
                date_of_birth, administrative_sex, postal_code, city, phone_number
            ) VALUES (
                %s, 'PAT-EXTRA', 'Extra', 'Row', NULL, '1980-01-01', 'U',
                NULL, 'Elsewhere', NULL
            )
            """,
            (created["id"],),
        )
    body = _verify(client, created["id"])
    assert body["verification"]["unexpected"] == 1
    assert body["verification"]["matching"] == 1
    assert body["verification"]["target_records_found"] == 2
    unexpected = [
        issue
        for issue in _verification_issues(client, created["id"])
        if issue["finding"] == "unexpected"
    ]
    assert len(unexpected) == 1
    assert unexpected[0]["expected_value"] == "(absent)"
    assert unexpected[0]["found_value"] == "PAT-EXTRA"
    assert "family_name=Extra" in unexpected[0]["explanation"]


def test_falsified_loader_counts_do_not_change_verification(client: TestClient) -> None:
    created = _create(
        client,
        "Falsified counts",
        patient_csv(patient_row("PAT-A"), patient_row("PAT-B")),
    )
    migrated = _migrate(client, created["id"])
    assert migrated["metrics"]["loaded"] == 2
    first = _verify(client, created["id"])
    assert first["verification"]["matching"] == 2
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE application.runs
            SET loaded = 0,
                blocked_at_load = loaded
            WHERE id = %s
            """,
            (created["id"],),
        )
    second = _verify(client, created["id"])
    assert second["metrics"]["loaded"] == 0
    assert second["metrics"]["blocked_at_load"] == 2
    assert second["verification_status"] == "passed"
    assert second["verification"]["matching"] == 2
    assert second["verification"]["missing"] == 0
    assert second["verification"]["expected_records"] == 2


def test_blocked_records_remain_in_the_expectation_comparison(
    client: TestClient,
) -> None:
    created = _create(client, "Blocked still expected", patient_csv(patient_row("PAT-SEED")))
    _store_transformed(
        created["id"],
        (
            _record(1, patient_ref="PAT-OK", family_name="Kept"),
            _record(2, patient_ref="PAT-BLOCK", administrative_sex="X"),
        ),
    )
    migrated = _migrate(client, created["id"])
    assert migrated["metrics"]["loaded"] == 1
    assert migrated["metrics"]["blocked_at_load"] == 1
    body = _verify(client, created["id"])
    assert body["verification"] == {
        "expected_records": 2,
        "target_records_found": 1,
        "matching": 1,
        "missing": 1,
        "unexpected": 0,
        "changed": 0,
    }
    missing = _verification_issues(client, created["id"])
    assert [issue["record_key"] for issue in missing] == ["PAT-BLOCK"]
    assert missing[0]["finding"] == "missing"
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE application.runs
            SET loaded = loaded + blocked_at_load,
                blocked_at_load = 0
            WHERE id = %s
            """,
            (created["id"],),
        )
    again = _verify(client, created["id"])
    assert again["metrics"]["loaded"] == 2
    assert again["metrics"]["blocked_at_load"] == 0
    assert again["verification_status"] == "issues-found"
    assert again["verification"]["missing"] == 1
    assert again["verification"]["expected_records"] == 2
    assert again["verification"]["matching"] == 1


def test_a_target_read_failure_is_not_issues_found(
    client: TestClient, monkeypatch
) -> None:
    created = _create(client, "Read failed", patient_csv(patient_row("PAT-7")))
    _migrate(client, created["id"])

    def fail(_run_id: str):
        raise TargetReadError(
            "The destination for this run could not be read. "
            "No verification issues were produced."
        )

    monkeypatch.setattr(target_reader, "read_patients", fail)
    failed = _verify(client, created["id"])
    assert failed["verification_status"] == "verification-failed"
    assert failed["verification"] is None
    assert "could not be read" in failed["verification_error"]
    assert failed["verification_attempts"][-1]["outcome"] == "verification-failed"
    assert _verification_issues(client, created["id"]) == []
    monkeypatch.undo()
    passed = _verify(client, created["id"])
    assert passed["verification_status"] == "passed"
    assert passed["verification"]["matching"] == 1
    monkeypatch.setattr(target_reader, "read_patients", fail)
    again = _verify(client, created["id"])
    assert again["verification_status"] == "verification-failed"
    assert again["verification"]["matching"] == 1
    assert _verification_issues(client, created["id"]) == []
    assert [item["outcome"] for item in again["verification_attempts"]] == [
        "verification-failed",
        "passed",
        "verification-failed",
    ]


def test_repeated_verification_keeps_notes_and_retires_empty_findings(
    client: TestClient,
) -> None:
    created = _create(
        client,
        "Repeat verify",
        patient_csv(
            patient_row("PAT-A", family_name="Alpha"),
            patient_row("PAT-B", family_name="Beta"),
        ),
    )
    run_id = created["id"]
    _migrate(client, run_id)
    with repository.transaction() as conn:
        conn.execute(
            """
            DELETE FROM target.patients
            WHERE migration_run_id = %s AND patient_ref = 'PAT-A'
            """,
            (run_id,),
        )
        conn.execute(
            """
            UPDATE target.patients
            SET family_name = 'Changed'
            WHERE migration_run_id = %s AND patient_ref = 'PAT-B'
            """,
            (run_id,),
        )
        conn.execute(
            """
            INSERT INTO target.patients (
                migration_run_id, patient_ref, family_name, given_name, middle_name,
                date_of_birth, administrative_sex, postal_code, city, phone_number
            ) VALUES (
                %s, 'PAT-C', 'See', 'Extra', NULL, '1980-01-01', 'M',
                NULL, NULL, NULL
            )
            """,
            (run_id,),
        )
    first = _verify(client, run_id)
    assert first["verification"]["missing"] == 1
    assert first["verification"]["changed"] == 1
    assert first["verification"]["unexpected"] == 1
    issues = _verification_issues(client, run_id)
    assert len(issues) == 3
    changed = next(issue for issue in issues if issue["finding"] == "changed")
    saved = client.patch(
        f"/api/issues/{changed['id']}",
        json={"resolution": "accepted", "note": "Ask the source owner"},
    )
    assert saved.status_code == 200
    second = _verify(client, run_id)
    assert len(second["verification_attempts"]) == 2
    again = _verification_issues(client, run_id)
    assert [issue["id"] for issue in again] == [issue["id"] for issue in issues]
    kept = next(issue for issue in again if issue["id"] == changed["id"])
    assert kept["note"] == "Ask the source owner"
    assert kept["resolution"] == "accepted"
    assert kept["found_value"] == "Changed"
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE target.patients
            SET family_name = 'Beta'
            WHERE migration_run_id = %s AND patient_ref = 'PAT-B'
            """,
            (run_id,),
        )
        conn.execute(
            """
            INSERT INTO target.patients (
                migration_run_id, patient_ref, family_name, given_name, middle_name,
                date_of_birth, administrative_sex, postal_code, city, phone_number
            ) VALUES (
                %s, 'PAT-A', 'Alpha', 'Ada', NULL, '1984-03-02', 'F',
                'SYN-100', 'Example City', '000-000-0000'
            )
            """,
            (run_id,),
        )
        conn.execute(
            """
            DELETE FROM target.patients
            WHERE migration_run_id = %s AND patient_ref = 'PAT-C'
            """,
            (run_id,),
        )
    third = _verify(client, run_id)
    assert third["verification_status"] == "passed"
    assert third["verification"]["matching"] == 2
    assert third["verification"]["changed"] == 0
    retained = _verification_issues(client, run_id)
    assert [issue["id"] for issue in retained] == [changed["id"]]
    assert retained[0]["note"] == "Ask the source owner"
    assert retained[0]["resolution"] == "accepted"
    assert OBSOLETE_FINDING_SENTENCE in retained[0]["explanation"]
    fourth = _verify(client, run_id)
    assert [issue["id"] for issue in _verification_issues(client, run_id)] == [
        changed["id"]
    ]
    assert fourth["verification_attempts"][-1]["outcome"] == "passed"
    assert retained[0]["explanation"].count(OBSOLETE_FINDING_SENTENCE) == 1
    reread = client.get(f"/api/issues/{changed['id']}").json()
    assert reread["explanation"].count(OBSOLETE_FINDING_SENTENCE) == 1


def test_a_corrupt_snapshot_fails_verification_and_is_left_unchanged(
    client: TestClient,
) -> None:
    created = _create(client, "Bad snapshot", patient_csv(patient_row("PAT-7")))
    bad_hash = "ab" * 32
    with repository.transaction() as conn:
        conn.execute(
            """
            INSERT INTO application.expectation_snapshots (
                run_id, profile_id, profile_version, engine_version, content_hash,
                record_count
            ) VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (created["id"], PATIENT_PROFILE.id, "v1", ENGINE_VERSION, bad_hash, 1),
        )
        conn.execute(
            """
            INSERT INTO application.expectation_records (
                run_id, position, record_number, source_line, values
            ) VALUES (%s, %s, %s, %s, %s::jsonb)
            """,
            (
                created["id"],
                0,
                1,
                2,
                json.dumps([{"name": "patient_ref", "value": "PAT-7"}]),
            ),
        )
        conn.execute(
            """
            UPDATE application.runs
            SET status = 'migrated', loaded = 1
            WHERE id = %s
            """,
            (created["id"],),
        )
    body = _verify(client, created["id"])
    assert body["verification_status"] == "verification-failed"
    assert body["verification"] is None
    assert "content hash" in body["verification_error"]
    assert _content_hash(created["id"]) == bad_hash
    assert _target_rows(created["id"]) == []
    assert _verification_issues(client, created["id"]) == []
    assert body["metrics"]["loaded"] == 1


def test_an_empty_snapshot_passes_until_a_row_appears(client: TestClient) -> None:
    created = _create(
        client,
        "Empty snapshot",
        patient_csv(patient_row("PAT-X", administrative_sex="X")),
    )
    migrated = _migrate(client, created["id"])
    assert migrated["metrics"]["loaded"] == 0
    assert migrated["metrics"]["transformation_rejected"] == 1
    passed = _verify(client, created["id"])
    assert passed["verification_status"] == "passed"
    assert passed["verification"] == {
        "expected_records": 0,
        "target_records_found": 0,
        "matching": 0,
        "missing": 0,
        "unexpected": 0,
        "changed": 0,
    }
    with repository.transaction() as conn:
        conn.execute(
            """
            INSERT INTO target.patients (
                migration_run_id, patient_ref, family_name, given_name, middle_name,
                date_of_birth, administrative_sex, postal_code, city, phone_number
            ) VALUES (
                %s, 'PAT-GHOST', 'Ghost', 'Row', NULL, '1980-01-01', 'U',
                NULL, NULL, NULL
            )
            """,
            (created["id"],),
        )
    found = _verify(client, created["id"])
    assert found["verification_status"] == "issues-found"
    assert found["verification"]["expected_records"] == 0
    assert found["verification"]["unexpected"] == 1
    assert found["verification"]["target_records_found"] == 1


def test_destination_reads_are_scoped_to_the_run(client: TestClient) -> None:
    first = _create(client, "Run A", patient_csv(patient_row("PAT-SAME", city="Alpha")))
    second = _create(client, "Run B", patient_csv(patient_row("PAT-SAME", city="Beta")))
    _migrate(client, first["id"])
    _migrate(client, second["id"])
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE target.patients
            SET family_name = 'Tampered'
            WHERE migration_run_id = %s
            """,
            (second["id"],),
        )
    left = _verify(client, first["id"])
    right = _verify(client, second["id"])
    assert left["verification_status"] == "passed"
    assert left["verification"]["target_records_found"] == 1
    assert left["verification"]["matching"] == 1
    assert right["verification_status"] == "issues-found"
    assert right["verification"]["changed"] == 1
    assert right["verification"]["target_records_found"] == 1
    issue = _verification_issues(client, second["id"])[0]
    assert issue["expected_value"] == "Northgate"
    assert issue["found_value"] == "Tampered"


def test_dates_and_nulls_match_until_they_change(client: TestClient) -> None:
    created = _create(
        client,
        "Dates and nulls",
        patient_csv(
            patient_row(
                "PAT-7",
                family_name="  Ng  ",
                middle_name="   ",
                administrative_sex=" female ",
            )
        ),
    )
    _migrate(client, created["id"])
    rows = target_reader.read_patients(created["id"])
    assert len(rows) == 1
    stored = dict(rows[0])
    assert stored["date_of_birth"] == "1984-03-02"
    assert stored["middle_name"] is None
    assert stored["family_name"] == "Ng"
    assert _target_rows(created["id"])[0]["date_of_birth"] == date(1984, 3, 2)
    assert _verify(client, created["id"])["verification_status"] == "passed"
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE target.patients
            SET date_of_birth = '1999-12-31',
                middle_name = 'Q'
            WHERE migration_run_id = %s
            """,
            (created["id"],),
        )
    body = _verify(client, created["id"])
    assert body["verification"]["changed"] == 1
    issues = {issue["field"]: issue for issue in _verification_issues(client, created["id"])}
    assert set(issues) == {"date_of_birth", "middle_name"}
    assert issues["date_of_birth"]["expected_value"] == "1984-03-02"
    assert issues["date_of_birth"]["found_value"] == "1999-12-31"
    assert issues["middle_name"]["expected_value"] == "(null)"
    assert issues["middle_name"]["found_value"] == "Q"
    assert len(_verification_issues(client, created["id"])) == 2


def test_changing_the_source_text_does_not_change_verification(
    client: TestClient,
) -> None:
    created = _create(client, "Source ignored", patient_csv(patient_row("PAT-7")))
    run_id = created["id"]
    _migrate(client, run_id)
    snapshot_hash = _content_hash(run_id)
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE application.source_records
            SET fields = (
                SELECT jsonb_agg(
                    CASE
                        WHEN item->>'name' = 'family_name'
                        THEN jsonb_set(item, '{value}', '"Tampered source"')
                        ELSE item
                    END
                )
                FROM jsonb_array_elements(fields) AS item
            )
            WHERE run_id = %s
            """,
            (run_id,),
        )
    source = repository.get_ingested_source(run_id)
    assert source is not None
    assert source.records[0].field("family_name") == "Tampered source"
    body = _verify(client, run_id)
    assert body["verification_status"] == "passed"
    assert body["verification"]["matching"] == 1
    assert _content_hash(run_id) == snapshot_hash


def test_verification_persists_across_a_new_process(client: TestClient) -> None:
    created = _create(client, "Restart verify", patient_csv(patient_row("PAT-7")))
    run_id = created["id"]
    _migrate(client, run_id)
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE target.patients
            SET city = 'Elsewhere'
            WHERE migration_run_id = %s
            """,
            (run_id,),
        )
    verified = _verify(client, run_id)
    issue = _verification_issues(client, run_id)[0]
    assert client.patch(
        f"/api/issues/{issue['id']}",
        json={"note": "kept after restart", "resolution": "confirmed-defect"},
    ).status_code == 200
    env = os.environ.copy()
    env["PYTHONPATH"] = str(BACKEND_DIR) + os.pathsep + env.get("PYTHONPATH", "")
    script = """
import json, sys
from app.repository import repository

run_id = sys.argv[1]
run = repository.get_run(run_id)
issues = repository.list_issues(run_id)
print(json.dumps({
    "status": None if run is None else run.verification_status.value,
    "matching": None if run is None or run.verification is None else run.verification.matching,
    "changed": None if run is None or run.verification is None else run.verification.changed,
    "attempts": 0 if run is None else len(run.verification_attempts),
    "outcome": None if run is None else run.verification_attempts[-1].outcome.value,
    "mode": None if run is None else run.verification_mode,
    "notes": [issue.note for issue in issues if issue.phase.value == "verification"],
    "resolutions": [
        issue.resolution.value for issue in issues if issue.phase.value == "verification"
    ],
}))
"""
    result = subprocess.run(
        [sys.executable, "-c", script, run_id],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload == {
        "status": "issues-found",
        "matching": verified["verification"]["matching"],
        "changed": 1,
        "attempts": 1,
        "outcome": "issues-found",
        "mode": "independent",
        "notes": ["kept after restart"],
        "resolutions": ["confirmed-defect"],
    }


def test_a_failed_verification_save_keeps_the_previous_state(
    client: TestClient, monkeypatch
) -> None:
    created = _create(client, "Rollback verify", patient_csv(patient_row("PAT-7")))
    run_id = created["id"]
    _migrate(client, run_id)
    before_hash = _content_hash(run_id)
    before_rows = _target_rows(run_id)
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE target.patients
            SET city = 'Elsewhere'
            WHERE migration_run_id = %s
            """,
            (run_id,),
        )

    def fail(_conn, _run) -> None:
        raise RuntimeError("verification save failed")

    monkeypatch.setattr(repository, "save_run", fail)
    with pytest.raises(RuntimeError, match="verification save failed"):
        operations.verify(run_id)
    kept = client.get(f"/api/runs/{run_id}").json()
    assert kept["verification_status"] == "not-run"
    assert kept["verification"] is None
    assert kept["verification_attempts"] == []
    assert _verification_issues(client, run_id) == []
    assert _content_hash(run_id) == before_hash
    assert len(_target_rows(run_id)) == len(before_rows)


def _issue_number(issue_id: str) -> int:
    return int(issue_id.removeprefix("iss-"))


@pytest.mark.parametrize(
    ("resolution", "note"),
    [
        ("accepted", ""),
        ("unreviewed", "Saved during verification"),
    ],
)
def test_a_review_saved_during_verification_is_not_deleted(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, resolution: str, note: str
) -> None:
    created = _create(client, "Overlap", patient_csv(patient_row("PAT-1")))
    run_id = created["id"]
    _migrate(client, run_id)
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE target.patients
            SET family_name = 'Changed'
            WHERE migration_run_id = %s AND patient_ref = 'PAT-1'
            """,
            (run_id,),
        )
    _verify(client, run_id)
    issue_id = _verification_issues(client, run_id)[0]["id"]
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE target.patients
            SET family_name = 'Northgate'
            WHERE migration_run_id = %s AND patient_ref = 'PAT-1'
            """,
            (run_id,),
        )
    original = repository.delete_blank_obsolete_verification_issues

    def save_then_decide(conn, issue_ids, *, phase="verification"):
        with get_pool().connection() as other:
            with other.transaction():
                other.execute(
                    """
                    UPDATE application.issues
                    SET resolution = %s, note = %s
                    WHERE id = %s
                    """,
                    (resolution, note, issue_id),
                )
        return original(conn, issue_ids, phase=phase)

    monkeypatch.setattr(
        repository,
        "delete_blank_obsolete_verification_issues",
        save_then_decide,
    )
    verified = _verify(client, run_id)
    assert verified["verification_status"] == "passed"
    assert verified["verification"]["matching"] == 1
    assert verified["verification"]["changed"] == 0
    kept = client.get(f"/api/issues/{issue_id}")
    assert kept.status_code == 200
    body = kept.json()
    assert body["resolution"] == resolution
    assert body["note"] == note
    assert OBSOLETE_FINDING_SENTENCE in body["explanation"]
    assert body["explanation"].count(OBSOLETE_FINDING_SENTENCE) == 1


def test_deleted_issue_ids_are_not_reused(client: TestClient) -> None:
    assert client.get("/api/issues/iss-012").status_code == 200
    try:
        with repository.transaction() as conn:
            rolled_back = repository.allocate_issue_ids(conn, 1)[0]
            raise RuntimeError("rollback allocation")
    except RuntimeError as error:
        assert str(error) == "rollback allocation"
    with repository.transaction() as conn:
        after_rollback = repository.allocate_issue_ids(conn, 1)[0]
    assert _issue_number(after_rollback) > _issue_number(rolled_back)
    assert _issue_number(after_rollback) > 12

    created = _create(client, "Id reuse", patient_csv(patient_row("PAT-1")))
    run_id = created["id"]
    _migrate(client, run_id)
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE target.patients
            SET family_name = 'Changed'
            WHERE migration_run_id = %s AND patient_ref = 'PAT-1'
            """,
            (run_id,),
        )
    _verify(client, run_id)
    deleted_id = _verification_issues(client, run_id)[0]["id"]
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE target.patients
            SET family_name = 'Northgate'
            WHERE migration_run_id = %s AND patient_ref = 'PAT-1'
            """,
            (run_id,),
        )
    passed = _verify(client, run_id)
    assert passed["verification_status"] == "passed"
    assert client.get(f"/api/issues/{deleted_id}").status_code == 404
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE target.patients
            SET family_name = 'Changed'
            WHERE migration_run_id = %s AND patient_ref = 'PAT-1'
            """,
            (run_id,),
        )
    _verify(client, run_id)
    reused = _verification_issues(client, run_id)[0]["id"]
    assert reused != deleted_id
    assert _issue_number(reused) > _issue_number(deleted_id)

    barrier = threading.Barrier(2)
    found: list[str] = []
    errors: list[BaseException] = []

    def allocate() -> None:
        try:
            with repository.transaction() as conn:
                barrier.wait(timeout=5)
                found.append(repository.allocate_issue_ids(conn, 1)[0])
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=allocate) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
        assert not thread.is_alive()
    assert errors == []
    assert len(found) == 2
    assert found[0] != found[1]


def test_verification_before_migration_is_refused(client: TestClient) -> None:
    created = _create(client, "Too early", patient_csv(patient_row("PAT-7")))
    refused = client.post(f"/api/runs/{created['id']}/verify")
    assert refused.status_code == 409
    assert client.get(f"/api/runs/{created['id']}").json()["verification_status"] == "not-run"


def test_reader_uses_a_separate_read_only_connection(monkeypatch) -> None:
    pool = get_pool()
    observed: dict[str, object] = {}
    real_connection = pool.connection

    def tracking():
        manager = real_connection()

        class Wrapper:
            def __enter__(self):
                conn = manager.__enter__()
                observed["pid"] = conn.info.backend_pid
                original = conn.execute

                def execute(query, params=None, **kwargs):
                    observed["read_only"] = conn.read_only
                    if params is None:
                        return original(query, **kwargs)
                    return original(query, params, **kwargs)

                conn.execute = execute
                return conn

            def __exit__(self, exc_type, exc, traceback):
                return manager.__exit__(exc_type, exc, traceback)

        return Wrapper()

    with repository.transaction() as conn:
        held = conn.execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"]
        monkeypatch.setattr(pool, "connection", tracking)
        target_reader.read_patients("run-1042")
    assert observed["read_only"] is True
    assert observed["pid"] != held
    with pool.connection() as conn:
        assert conn.read_only is not True
        with conn.transaction():
            conn.execute("CREATE TEMP TABLE verification_write_probe (id integer)")
            conn.execute("INSERT INTO verification_write_probe VALUES (1)")


def test_a_read_only_transaction_cannot_change_the_destination() -> None:
    with get_pool().connection() as conn:
        previous = conn.read_only
        conn.read_only = True
        try:
            with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
                with conn.transaction():
                    conn.execute("DELETE FROM target.patients")
        finally:
            conn.read_only = previous
