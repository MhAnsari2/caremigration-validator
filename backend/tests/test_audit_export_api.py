"""Audit history and CSV export of stored issues."""

import csv
import io
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from psycopg.errors import CheckViolation

from app.export_format import COLUMNS
from app.fixtures import PATIENT_PROFILE
from app.models import ResolutionStatus
from app.operations import save_issue_resolution
from app.repository import repository
from samples import csv_upload, patient_csv, patient_row

BACKEND_DIR = Path(__file__).resolve().parents[1]


def test_create_migrate_and_verify_are_audited_in_order(client: TestClient) -> None:
    created = _create(client, "Audit rehearsal", patient_csv(patient_row("PAT-1")))
    run_id = created["id"]
    _migrate(client, run_id)
    verified = _verify(client, run_id)
    assert verified["verification_status"] == "passed"
    refused = client.post(f"/api/runs/{run_id}/migrate")
    assert refused.status_code == 409

    events = _events(client, run_id)
    assert [event["event_type"] for event in events] == [
        "run_created",
        "readiness_completed",
        "migration_completed",
        "verification_attempted",
    ]
    ids = [event["id"] for event in events]
    assert ids == sorted(ids)
    assert ids == list(range(ids[0], ids[0] + len(ids)))
    stamps = [event["occurred_at"] for event in events]
    assert stamps == sorted(stamps)
    assert events[0]["new_values"]["name"] == "Audit rehearsal"
    assert events[0]["new_values"]["profile_version"] == "v1"
    assert events[0]["issue_id"] is None
    assert events[1]["new_values"]["records_read"] == 1
    assert events[1]["new_values"]["readiness_rejected"] == 0
    assert events[2]["previous_values"]["status"] == "ready-to-migrate"
    assert events[2]["new_values"]["status"] == "migrated"
    assert events[2]["new_values"]["loaded"] == 1
    assert events[3]["previous_values"]["verification_status"] == "not-run"
    assert events[3]["new_values"]["outcome"] == "passed"
    assert events[3]["new_values"]["matching"] == 1
    assert "user" not in events[0]["summary"].lower()

    again = client.post(f"/api/runs/run-1043/migrate")
    assert again.status_code == 409
    assert _events(client, "run-1043") == []


def test_resolution_changes_record_previous_values_and_ignore_noops(
    client: TestClient,
) -> None:
    unchanged = client.patch(
        "/api/issues/iss-007",
        json={"resolution": "unreviewed"},
    )
    assert unchanged.status_code == 200
    assert _events(client, "run-1043") == []

    noted = client.patch("/api/issues/iss-007", json={"note": "only the note"})
    assert noted.json()["resolution"] == "unreviewed"
    accepted = client.patch(
        "/api/issues/iss-007",
        json={"resolution": "accepted"},
    )
    assert accepted.json()["note"] == "only the note"
    events = _events(client, "run-1043")
    assert [event["event_type"] for event in events] == [
        "resolution_changed",
        "resolution_changed",
    ]
    assert events[0]["issue_id"] == "iss-007"
    assert events[0]["previous_values"] == {"resolution": "unreviewed", "note": ""}
    assert events[0]["new_values"]["note"] == "only the note"
    assert events[0]["new_values"]["resolution"] == "unreviewed"
    assert events[1]["previous_values"]["resolution"] == "unreviewed"
    assert events[1]["previous_values"]["note"] == "only the note"
    assert events[1]["new_values"]["resolution"] == "accepted"
    assert events[1]["new_values"]["note"] == "only the note"
    assert events[0]["id"] < events[1]["id"]


def test_overlapping_resolution_saves_record_each_committed_value() -> None:
    locked = threading.Event()
    errors: list[BaseException] = []

    def first() -> None:
        try:
            with repository.transaction() as conn:
                save_issue_resolution(
                    conn,
                    "iss-007",
                    resolution=ResolutionStatus.ACCEPTED,
                    note="first note",
                )
                locked.set()
                conn.execute("SELECT pg_sleep(1)")
        except BaseException as exc:
            errors.append(exc)
            locked.set()

    def second() -> None:
        try:
            assert locked.wait(timeout=5)
            with repository.transaction() as conn:
                save_issue_resolution(
                    conn,
                    "iss-007",
                    resolution=ResolutionStatus.CONFIRMED_DEFECT,
                    note=None,
                )
        except BaseException as exc:
            errors.append(exc)

    thread_a = threading.Thread(target=first)
    thread_b = threading.Thread(target=second)
    thread_a.start()
    thread_b.start()
    thread_a.join(timeout=5)
    thread_b.join(timeout=5)
    assert errors == []
    assert not thread_a.is_alive()
    assert not thread_b.is_alive()
    events = repository.list_audit_events("run-1043")
    assert [event.event_type for event in events] == [
        "resolution_changed",
        "resolution_changed",
    ]
    assert events[0].previous_values == {"resolution": "unreviewed", "note": ""}
    assert events[0].new_values == {"resolution": "accepted", "note": "first note"}
    assert events[1].previous_values == {"resolution": "accepted", "note": "first note"}
    assert events[1].new_values == {
        "resolution": "confirmed-defect",
        "note": "first note",
    }
    issue = repository.get_issue("iss-007")
    assert issue is not None
    assert issue.resolution is ResolutionStatus.CONFIRMED_DEFECT
    assert issue.note == "first note"


def test_audit_update_and_delete_do_not_change_history(client: TestClient) -> None:
    client.patch("/api/issues/iss-008", json={"resolution": "false-positive"})
    before = _events(client, "run-1043")
    assert len(before) == 1
    with repository.transaction() as conn:
        conn.execute("UPDATE application.audit_events SET summary = 'rewritten'")
        conn.execute("DELETE FROM application.audit_events")
    assert _events(client, "run-1043") == before


def test_audit_rolls_back_with_the_issue_update() -> None:
    with pytest.raises(CheckViolation):
        with repository.transaction() as conn:
            save_issue_resolution(
                conn,
                "iss-007",
                resolution=ResolutionStatus.ACCEPTED,
                note="should not remain",
            )
            conn.execute(
                "UPDATE application.runs SET loaded = -1 WHERE id = 'run-1043'"
            )
    issue = repository.get_issue("iss-007")
    assert issue is not None
    assert issue.resolution is ResolutionStatus.UNREVIEWED
    assert issue.note == ""
    assert repository.list_audit_events("run-1043") == []


def test_audit_survives_restart_and_removal_of_an_obsolete_issue(
    client: TestClient,
) -> None:
    created = _create(client, "Restart audit", patient_csv(patient_row("PAT-KEEP")))
    run_id = created["id"]
    _migrate(client, run_id)
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE target.patients
            SET family_name = 'Changed'
            WHERE migration_run_id = %s AND patient_ref = 'PAT-KEEP'
            """,
            (run_id,),
        )
    _verify(client, run_id)
    issues = client.get(f"/api/runs/{run_id}/issues").json()["items"]
    changed = next(issue for issue in issues if issue["phase"] == "verification")
    assert changed["current"] is True
    issue_id = changed["id"]
    saved = client.patch(
        f"/api/issues/{issue_id}",
        json={"resolution": "accepted", "note": "kept after restart"},
    )
    assert saved.status_code == 200
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE target.patients
            SET family_name = 'Northgate'
            WHERE migration_run_id = %s AND patient_ref = 'PAT-KEEP'
            """,
            (run_id,),
        )
    historical = _verify(client, run_id)
    assert historical["verification_status"] == "passed"
    retained = client.get(f"/api/issues/{issue_id}").json()
    assert retained["current"] is False
    assert retained["resolution"] == "accepted"
    assert retained["note"] == "kept after restart"

    cleared = client.patch(
        f"/api/issues/{issue_id}",
        json={"resolution": "unreviewed", "note": ""},
    )
    assert cleared.status_code == 200
    _verify(client, run_id)
    assert client.get(f"/api/issues/{issue_id}").status_code == 404

    events = _events(client, run_id)
    resolution_events = [
        event for event in events if event["event_type"] == "resolution_changed"
    ]
    assert [event["issue_id"] for event in resolution_events] == [
        issue_id,
        issue_id,
    ]
    removed = [
        event
        for event in events
        if event["event_type"] == "verification_attempted"
        and issue_id in event["new_values"].get("removed_issue_ids", [])
    ]
    assert removed
    assert "kept after restart" in resolution_events[0]["new_values"]["note"]

    env = os.environ.copy()
    env["PYTHONPATH"] = str(BACKEND_DIR) + os.pathsep + env.get("PYTHONPATH", "")
    script = """
import json, sys
from fastapi.testclient import TestClient
from app.main import app
run_id, issue_id = sys.argv[1], sys.argv[2]
with TestClient(app) as restarted:
    events = restarted.get(f"/api/runs/{run_id}/audit").json()["items"]
print(json.dumps({
    "types": [event["event_type"] for event in events],
    "issue_ids": [event["issue_id"] for event in events if event["issue_id"]],
    "removed": [
        event["new_values"].get("removed_issue_ids", [])
        for event in events
        if event["event_type"] == "verification_attempted"
    ],
}))
"""
    result = subprocess.run(
        [sys.executable, "-c", script, run_id, issue_id],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["types"][:4] == [
        "run_created",
        "readiness_completed",
        "migration_completed",
        "verification_attempted",
    ]
    assert payload["issue_ids"].count(issue_id) == 2
    assert [issue_id] in payload["removed"]


def test_export_uses_stored_rows_for_every_phase_and_an_empty_filter(
    client: TestClient,
) -> None:
    response = client.get("/api/runs/run-1043/export")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert 'filename="run-1043-issues.csv"' in response.headers["content-disposition"]
    rows = _parse(response.content)
    assert rows[0] == list(COLUMNS)
    body = rows[1:]
    phases = {row[COLUMNS.index("phase")] for row in body}
    assert phases == {"readiness", "transformation", "loading", "verification"}
    by_id = {row[COLUMNS.index("issue_id")]: row for row in body}
    loading = by_id["iss-006"]
    assert loading[COLUMNS.index("database_constraint")] == "UNIQUE (patient_ref)"
    assert loading[COLUMNS.index("attempted_value")] == "PAT-1021"
    assert loading[COLUMNS.index("source_value")] == ""
    missing = by_id["iss-007"]
    assert missing[COLUMNS.index("expected_value")] == "PAT-1024"
    assert missing[COLUMNS.index("found_value")] == "(absent)"
    assert missing[COLUMNS.index("finding_state")] == "current"
    assert missing[COLUMNS.index("resolution")] == "unreviewed"
    unexpected = by_id["iss-009"]
    assert unexpected[COLUMNS.index("resolution")] == "false-positive"
    assert "earlier experiment" in unexpected[COLUMNS.index("note")]
    assert unexpected[COLUMNS.index("profile_version")] == "v1"
    assert unexpected[COLUMNS.index("engine_version")] == "0.1.0"
    assert len(body) == client.get("/api/runs/run-1043/issues").json()["total"]

    empty = client.get(
        "/api/runs/run-1043/export",
        params={"phase": "loading", "resolution": "accepted"},
    )
    assert _parse(empty.content) == [list(COLUMNS)]
    missing_run = client.get("/api/runs/run-missing/export")
    assert missing_run.status_code == 404


def test_export_includes_every_filtered_issue_past_the_first_page(
    client: TestClient,
) -> None:
    rows = tuple(
        patient_row(f"PAT-{index}", family_name="") for index in range(201)
    )
    created = _create(client, "Wide rejection", patient_csv(*rows))
    run_id = created["id"]
    listed = client.get(f"/api/runs/{run_id}/issues", params={"limit": 200})
    assert listed.json()["total"] == 201
    assert len(listed.json()["items"]) == 200
    exported = _parse(client.get(f"/api/runs/{run_id}/export").content)
    assert len(exported) == 202
    assert {row[COLUMNS.index("phase")] for row in exported[1:]} == {"readiness"}
    keys = {row[COLUMNS.index("record_key")] for row in exported[1:]}
    assert "PAT-200" in keys
    assert len(keys) == 201

    one = _parse(
        client.get(f"/api/runs/{run_id}/export", params={"search": "PAT-200"}).content
    )
    assert [row[COLUMNS.index("record_key")] for row in one[1:]] == ["PAT-200"]
    assert one[1][COLUMNS.index("source_value")] == ""

    none = client.get(
        f"/api/runs/{run_id}/export",
        params={"phase": "verification"},
    )
    assert _parse(none.content) == [list(COLUMNS)]


def test_export_escapes_formula_bypasses_without_rewriting_the_stored_note(
    client: TestClient,
) -> None:
    created = _create(
        client,
        "Formula bypasses",
        patient_csv(patient_row("PAT-BY", family_name="")),
    )
    run_id = created["id"]
    issue_id = client.get(f"/api/runs/{run_id}/issues").json()["items"][0]["id"]
    notes = ("\n=1+1", " =1+1", "＝1+1", "Reviewed.\nStill open.")
    for note in notes:
        saved = client.patch(f"/api/issues/{issue_id}", json={"note": note})
        assert saved.status_code == 200
        assert saved.json()["note"] == note
        fetched = client.get(f"/api/issues/{issue_id}")
        assert fetched.status_code == 200
        assert fetched.json()["note"] == note
        exported = _parse(client.get(f"/api/runs/{run_id}/export").content)[1]
        expected = note if note.startswith("Reviewed.") else f"'{note}"
        assert exported[COLUMNS.index("note")] == expected


def test_export_protects_formulas_and_keeps_special_characters(
    client: TestClient,
) -> None:
    created = _create(
        client,
        "Special values",
        patient_csv(patient_row("PAT-EQ", date_of_birth="=1980-01-01")),
    )
    run_id = created["id"]
    issue_id = client.get(f"/api/runs/{run_id}/issues").json()["items"][0]["id"]
    note = '+Line 1, "quoted"\n佐藤\r\ncafé'
    saved = client.patch(f"/api/issues/{issue_id}", json={"note": note})
    assert saved.status_code == 200
    row = _parse(client.get(f"/api/runs/{run_id}/export").content)[1]
    assert row[COLUMNS.index("source_value")] == "'=1980-01-01"
    assert row[COLUMNS.index("note")] == f"'{note}"
    assert row[COLUMNS.index("resolution")] == "unreviewed"
    assert "佐藤" in row[COLUMNS.index("note")]
    assert 'quoted' in row[COLUMNS.index("note")]


def test_historical_finding_is_labeled_in_the_export(client: TestClient) -> None:
    created = _create(client, "History export", patient_csv(patient_row("PAT-H")))
    run_id = created["id"]
    _migrate(client, run_id)
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE target.patients
            SET family_name = 'Changed'
            WHERE migration_run_id = %s AND patient_ref = 'PAT-H'
            """,
            (run_id,),
        )
    _verify(client, run_id)
    issue = client.get(f"/api/runs/{run_id}/issues").json()["items"][0]
    client.patch(
        f"/api/issues/{issue['id']}",
        json={"resolution": "confirmed-defect", "note": "Still tracking"},
    )
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE target.patients
            SET family_name = 'Northgate'
            WHERE migration_run_id = %s AND patient_ref = 'PAT-H'
            """,
            (run_id,),
        )
    _verify(client, run_id)
    row = _parse(
        client.get(
            f"/api/runs/{run_id}/export",
            params={"phase": "verification"},
        ).content
    )[1]
    assert row[COLUMNS.index("finding_state")] == "historical"
    assert row[COLUMNS.index("expected_value")] == "Northgate"
    assert row[COLUMNS.index("found_value")] == "Changed"
    assert row[COLUMNS.index("resolution")] == "confirmed-defect"
    assert row[COLUMNS.index("note")] == "Still tracking"
    assert row[COLUMNS.index("phase")] == "verification"


def _create(client: TestClient, name: str, body: bytes) -> dict:
    response = client.post(
        "/api/runs",
        data={"name": name, "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=body),
    )
    assert response.status_code == 201, response.text
    return response.json()


def _migrate(client: TestClient, run_id: str) -> dict:
    response = client.post(f"/api/runs/{run_id}/migrate")
    assert response.status_code == 200, response.text
    return response.json()


def _verify(client: TestClient, run_id: str) -> dict:
    response = client.post(f"/api/runs/{run_id}/verify")
    assert response.status_code == 200, response.text
    return response.json()


def _events(client: TestClient, run_id: str) -> list[dict]:
    response = client.get(f"/api/runs/{run_id}/audit")
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _parse(payload: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(payload.decode("utf-8-sig"))))
