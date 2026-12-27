import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from psycopg.errors import CheckViolation, ForeignKeyViolation, UniqueViolation

from app.db import get_pool, prepare_database
from app.fixtures import PATIENT_PROFILE, RUNS
from app.repository import repository
from app.seed import SEED_KEY, seed_fixtures_if_needed
from samples import csv_upload, patient_csv, patient_row

BACKEND_DIR = Path(__file__).resolve().parents[1]
APP_DIR = BACKEND_DIR / "app"


def test_migration_file_is_applied_once():
    prepare_database()
    prepare_database()
    with repository.transaction() as conn:
        versions = conn.execute(
            "SELECT version FROM application.schema_migrations ORDER BY version"
        ).fetchall()
        schemas = conn.execute(
            """
            SELECT nspname FROM pg_namespace
            WHERE nspname IN ('application', 'target')
            ORDER BY nspname
            """
        ).fetchall()
        application_tables = conn.execute(
            """
            SELECT table_name FROM information_schema.tables
            WHERE table_schema = 'application'
            ORDER BY table_name
            """
        ).fetchall()
        target_tables = conn.execute(
            """
            SELECT table_name FROM information_schema.tables
            WHERE table_schema = 'target'
            ORDER BY table_name
            """
        ).fetchall()
    assert [row["version"] for row in versions] == [
        "0001_application_and_target.sql",
        "0002_ingested_source.sql",
        "0003_readiness_outcomes.sql",
        "0004_expectation_snapshots.sql",
        "0005_expectation_snapshot_append.sql",
        "0006_target_patients.sql",
        "0007_issue_id_sequence.sql",
        "0008_audit_and_finding_state.sql",
        "0009_column_mappings.sql",
        "0010_configuration_revisions.sql",
        "0011_target_facilities.sql",
        "0012_source_corrections.sql",
        "0013_issue_record_provenance.sql",
        "0014_external_comparisons.sql",
        "0015_external_comparison_attempts_append_only.sql",
    ]
    stage9 = (APP_DIR / "migrations" / "0004_expectation_snapshots.sql").read_text(
        encoding="utf-8"
    ).lower()
    assert "update application.runs" not in stage9
    assert "delete from" not in stage9
    assert [row["nspname"] for row in schemas] == ["application", "target"]
    assert [row["table_name"] for row in application_tables] == [
        "audit_events",
        "configuration_revisions",
        "expectation_records",
        "expectation_snapshots",
        "external_comparison_attempts",
        "issues",
        "migration_configurations",
        "revised_input_corrections",
        "revised_inputs",
        "runs",
        "schema_migrations",
        "seed_state",
        "source_batches",
        "source_correction_drafts",
        "source_correction_items",
        "source_records",
        "verification_attempts",
    ]
    assert [row["table_name"] for row in target_tables] == ["facilities", "patients"]
    stage10 = (APP_DIR / "migrations" / "0006_target_patients.sql").read_text(
        encoding="utf-8"
    ).lower()
    assert "update application" not in stage10
    assert "delete from" not in stage10
    assert "create table target.patients" in stage10
    assert (APP_DIR / "migrations" / "0001_application_and_target.sql").is_file()


def test_repository_does_not_own_migrate_or_verify():
    source = (APP_DIR / "repository.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    names: set[str] = set()
    imported: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ClassDef):
            names.add(node.name)
            for child in node.body:
                if isinstance(child, ast.FunctionDef):
                    names.add(child.name)
        elif isinstance(node, ast.FunctionDef):
            names.add(node.name)
    assert "migrate" not in names
    assert "verify" not in names
    assert "app.operations" not in imported
    operations = (APP_DIR / "operations.py").read_text(encoding="utf-8").lower()
    assert "insert " not in operations
    assert "select " not in operations
    assert "into target" not in operations
    assert "from target" not in operations
    for path in APP_DIR.rglob("*.py"):
        assert "sqlite" not in path.read_text(encoding="utf-8").lower()
    assert "sqlite" not in (BACKEND_DIR / "pyproject.toml").read_text(encoding="utf-8").lower()


def test_fixture_timestamps_and_issue_page_round_trip(client: TestClient):
    run = client.get("/api/runs/run-1043").json()
    assert run["created_at"] == "2026-09-04T14:12:00Z"
    assert run["verification_attempts"][0]["attempted_at"] == "2026-09-04T14:18:00Z"
    assert run["verification_attempts"][0]["summary"] == (
        "3 discrepancies found against 414 expected records."
    )

    lowered = client.get("/api/runs/run-1043/issues", params={"search": "pat-1027"})
    assert lowered.json()["total"] == 1
    assert lowered.json()["items"][0]["check_id"] == "VFY-CHG-01"

    note_only = client.patch("/api/issues/iss-003", json={"note": "only the note"})
    assert note_only.status_code == 200
    assert note_only.json()["resolution"] == "unreviewed"
    resolution_only = client.patch(
        "/api/issues/iss-003",
        json={"resolution": "false-positive"},
    )
    assert resolution_only.json()["note"] == "only the note"
    assert resolution_only.json()["resolution"] == "false-positive"

    page = client.get("/api/runs/run-1043/issues", params={"limit": 2, "offset": 2})
    body = page.json()
    assert page.status_code == 200
    assert body["total"] == 9
    assert body["limit"] == 2
    assert body["offset"] == 2
    assert len(body["items"]) == 2
    assert [item["id"] for item in body["items"]] == ["iss-003", "iss-004"]


def test_seed_does_not_duplicate_or_overwrite_edits(client: TestClient):
    created = client.post(
        "/api/runs",
        data={"name": "Analyst rehearsal", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(),
    )
    assert created.status_code == 201
    assert created.json()["id"] == "run-1044"
    edited = client.patch(
        "/api/issues/iss-002",
        json={"note": "analyst edit"},
    )
    assert edited.status_code == 200

    assert seed_fixtures_if_needed() is False
    assert seed_fixtures_if_needed() is False

    runs = client.get("/api/runs").json()
    assert runs["total"] == 7
    assert [item["id"] for item in runs["items"]].count("run-1043") == 1
    assert client.get("/api/issues/iss-002").json()["note"] == "analyst edit"
    with repository.transaction() as conn:
        marker = conn.execute(
            "SELECT seed_key FROM application.seed_state WHERE seed_key = %s",
            (SEED_KEY,),
        ).fetchone()
    assert marker is not None


def test_prepare_database_again_skips_migrations_and_keeps_edits(client: TestClient):
    edited = client.patch(
        "/api/issues/iss-002",
        json={"note": "kept across startup"},
    )
    assert edited.status_code == 200
    with repository.transaction() as conn:
        before = [
            row["version"]
            for row in conn.execute(
                "SELECT version FROM application.schema_migrations ORDER BY version"
            ).fetchall()
        ]
    prepare_database()
    assert client.get("/api/issues/iss-002").json()["note"] == "kept across startup"
    with repository.transaction() as conn:
        after = [
            row["version"]
            for row in conn.execute(
                "SELECT version FROM application.schema_migrations ORDER BY version"
            ).fetchall()
        ]
        markers = conn.execute(
            "SELECT count(*) AS n FROM application.seed_state"
        ).fetchone()
    assert after == before
    assert before
    assert markers["n"] == 1


def test_ingested_records_and_profile_version_survive_process_restart(
    client: TestClient,
):
    created = client.post(
        "/api/runs",
        data={"name": "Restart rehearsal", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(
            body=patient_csv(
                patient_row("PAT-9001", given_name="  Lin  "),
                patient_row("PAT-9002", family_name="", date_of_birth="1980-00-00"),
            )
        ),
    ).json()
    assert created["status"] == "ready-to-migrate"
    assert created["profile_version"] == "v1"
    assert created["metrics"]["records_read"] == 2
    assert created["metrics"]["readiness_rejected"] == 1
    client.patch(
        "/api/issues/iss-002",
        json={"resolution": "accepted", "note": "kept after restart"},
    )

    env = os.environ.copy()
    env["PYTHONPATH"] = str(BACKEND_DIR) + os.pathsep + env.get("PYTHONPATH", "")
    script = """
import json, sys
from fastapi.testclient import TestClient
from app.main import app
from app.repository import repository

run_id = sys.argv[1]
with TestClient(app) as restarted:
    runs = restarted.get("/api/runs").json()
    issue = restarted.get("/api/issues/iss-002").json()
    stored = restarted.get(f"/api/runs/{run_id}").json()
    issues = restarted.get(f"/api/runs/{run_id}/issues").json()
    source = repository.get_ingested_source(run_id)
    flags = repository.list_readiness_eligibility(run_id)
print(json.dumps({
    "total": runs["total"],
    "ids": [item["id"] for item in runs["items"]],
    "note": issue["note"],
    "resolution": issue["resolution"],
    "status": stored["status"],
    "profile_id": stored["profile_id"],
    "profile_version": stored["profile_version"],
    "records_read": stored["metrics"]["records_read"],
    "readiness_rejected": stored["metrics"]["readiness_rejected"],
    "loaded": stored["metrics"]["loaded"],
    "created_issue_count": issues["total"],
    "checks": [item["check_id"] for item in issues["items"]],
    "source_values": [item["source_value"] for item in issues["items"]],
    "source_profile": None if source is None else source.profile_id,
    "source_version": None if source is None else source.profile_version,
    "patient_ref": None if source is None else source.records[0].field("patient_ref"),
    "given_name": None if source is None else source.records[0].field("given_name"),
    "family_name": None if source is None else source.records[1].field("family_name"),
    "record_count": None if source is None else len(source.records),
    "eligibility": flags,
}))
"""
    result = subprocess.run(
        [sys.executable, "-c", script, created["id"]],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["total"] == 7
    assert payload["ids"].count("run-1043") == 1
    assert created["id"] in payload["ids"]
    assert payload["note"] == "kept after restart"
    assert payload["resolution"] == "accepted"
    assert payload["status"] == "ready-to-migrate"
    assert payload["profile_id"] == "profile-patient-v1"
    assert payload["profile_version"] == "v1"
    assert payload["records_read"] == 2
    assert payload["readiness_rejected"] == 1
    assert payload["loaded"] == 0
    assert payload["created_issue_count"] == 2
    assert payload["checks"] == ["RDY-FMT-01", "RDY-REQ-01"]
    assert payload["source_values"] == ["1980-00-00", ""]
    assert payload["source_profile"] == "profile-patient-v1"
    assert payload["source_version"] == "v1"
    assert payload["patient_ref"] == "PAT-9001"
    assert payload["given_name"] == "  Lin  "
    assert payload["family_name"] == ""
    assert payload["record_count"] == 2
    assert payload["eligibility"] == [[1, True], [2, False]]


def test_unbalanced_migrated_run_is_rejected_and_not_stored():
    with pytest.raises(CheckViolation) as caught:
        with repository.transaction() as conn:
            conn.execute(
                """
                INSERT INTO application.runs (
                    id, name, status, created_at, source_file_name, profile_id,
                    profile_version, engine_version, records_read, readiness_rejected,
                    transformation_rejected, blocked_at_load, loaded,
                    verification_status
                ) VALUES (
                    'run-unbalanced', 'Unbalanced', 'migrated',
                    '2026-09-01T00:00:00Z', 'legacy.csv', 'profile-patient-v1',
                    'v1', '0.1.0', 10, 0, 0, 0, 0, 'not-run'
                )
                """
            )
    assert caught.value.diag.constraint_name == "runs_migrated_count_invariant"
    assert repository.get_run("run-unbalanced") is None


def test_run_insert_rolls_back_when_the_issue_row_is_invalid():
    run = next(item for item in RUNS if item.id == "run-1042")
    copied = run.model_copy(update={"id": "run-rollback"}, deep=True)
    with pytest.raises(CheckViolation) as caught:
        with repository.transaction() as conn:
            repository.insert_run(conn, copied)
            conn.execute(
                """
                INSERT INTO application.issues (
                    id, run_id, phase, record_key, check_id, check_name,
                    explanation, severity, resolution, note, field, source_value
                ) VALUES (
                    'iss-rollback', 'run-rollback', 'readiness', 'PAT-1', 'RDY-1',
                    'Name', 'Because', 'high', 'unreviewed', '', 'patient_ref', NULL
                )
                """
            )
    assert caught.value.diag.constraint_name == "issues_phase_columns"
    assert repository.get_run("run-rollback") is None
    with repository.transaction() as conn:
        leftover = conn.execute(
            """
            SELECT run_id FROM application.verification_attempts
            WHERE run_id = %s
            """,
            ("run-rollback",),
        ).fetchone()
    assert leftover is None


def test_issue_requires_an_existing_run_and_run_ids_are_unique():
    with pytest.raises(ForeignKeyViolation):
        with repository.transaction() as conn:
            conn.execute(
                """
                INSERT INTO application.issues (
                    id, run_id, phase, record_key, check_id, check_name,
                    explanation, severity, resolution, note, field, source_value
                ) VALUES (
                    'iss-missing-run', 'run-does-not-exist', 'readiness', 'PAT-1',
                    'RDY-1', 'Name', 'Because', 'high', 'unreviewed', '',
                    'patient_ref', '(empty)'
                )
                """
            )
    assert repository.get_issue("iss-missing-run") is None

    existing = repository.get_run("run-1043")
    assert existing is not None
    with pytest.raises(UniqueViolation):
        with repository.transaction() as conn:
            repository.insert_run(conn, existing)
    reread = repository.get_run("run-1043")
    assert reread == existing


def test_pool_can_be_opened():
    with get_pool().connection() as conn:
        row = conn.execute("SELECT current_setting('TIMEZONE') AS timezone").fetchone()
    assert row["timezone"] == "UTC"
