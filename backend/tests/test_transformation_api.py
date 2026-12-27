"""Transformation outcomes, snapshot storage, and the not-loaded state."""

import hashlib
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.expectation import ExpectationIntegrityError
from app.fixtures import ENGINE_VERSION, PATIENT_PROFILE, RUNS
from app.models import RunStatus
from app.repository import repository
from samples import csv_upload, patient_csv, patient_row

BACKEND_DIR = Path(__file__).resolve().parents[1]

CANONICAL = (
    '{"engine_version":"0.1.0","profile_id":"profile-patient-v1",'
    '"profile_version":"v1","records":[{"record_number":1,"source_line":2,'
    '"values":[{"name":"patient_ref","value":"PAT-7"},'
    '{"name":"family_name","value":"Ng"},'
    '{"name":"given_name","value":"Ada  Lin"},'
    '{"name":"middle_name","value":null},'
    '{"name":"date_of_birth","value":"1984-03-02"},'
    '{"name":"administrative_sex","value":"F"},'
    '{"name":"postal_code","value":null},'
    '{"name":"city","value":"Example City"},'
    '{"name":"phone_number","value":"000-000-0000"}]}]}'
)
EMPTY_CANONICAL = (
    '{"engine_version":"0.1.0","profile_id":"profile-patient-v1",'
    '"profile_version":"v1","records":[]}'
)


def _normalized_upload() -> bytes:
    return patient_csv(
        patient_row(
            "PAT-7",
            family_name="  Ng  ",
            given_name="Ada  Lin",
            middle_name="   ",
            administrative_sex=" female ",
            postal_code="",
            city="  Example City  ",
            phone_number=" 000-000-0000 ",
        )
    )


def test_migrate_stores_the_handwritten_snapshot_and_loads_it(
    client: TestClient,
) -> None:
    created = client.post(
        "/api/runs",
        data={"name": "Transform one", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=_normalized_upload()),
    )
    assert created.status_code == 201
    run_id = created.json()["id"]
    started = client.post(f"/api/runs/{run_id}/migrate")
    assert started.status_code == 200
    body = started.json()
    assert body["status"] == "migrated"
    assert body["verification_available"] is True
    assert body["verification_mode"] == "independent"
    assert body["metrics"] == {
        "records_read": 1,
        "readiness_rejected": 0,
        "transformation_rejected": 0,
        "blocked_at_load": 0,
        "loaded": 1,
    }
    assert body["verification_status"] == "not-run"
    assert body["verification"] is None
    digest = hashlib.sha256(CANONICAL.encode("utf-8")).hexdigest()
    stored = repository.get_expectation_snapshot(run_id)
    assert stored is not None
    assert stored.content_hash == digest
    assert stored.profile_version == "v1"
    assert stored.engine_version == ENGINE_VERSION
    assert stored.records[0].record_number == 1
    assert stored.records[0].source_line == 2
    assert dict(stored.records[0].values)["given_name"] == "Ada  Lin"
    assert dict(stored.records[0].values)["middle_name"] is None
    assert dict(stored.records[0].values)["administrative_sex"] == "F"
    source = repository.get_ingested_source(run_id)
    assert source is not None
    assert source.records[0].field("family_name") == "  Ng  "
    assert source.records[0].field("administrative_sex") == " female "
    assert source.records[0].field("middle_name") == "   "
    with repository.transaction() as conn:
        stored_row = conn.execute(
            """
            SELECT patient_ref, family_name, given_name, middle_name, date_of_birth,
                   administrative_sex, postal_code, city, phone_number
            FROM target.patients
            WHERE migration_run_id = %s
            """,
            (run_id,),
        ).fetchone()
    assert dict(stored_row) == {
        "patient_ref": "PAT-7",
        "family_name": "Ng",
        "given_name": "Ada  Lin",
        "middle_name": None,
        "date_of_birth": date(1984, 3, 2),
        "administrative_sex": "F",
        "postal_code": None,
        "city": "Example City",
        "phone_number": "000-000-0000",
    }
    again = client.post(f"/api/runs/{run_id}/migrate")
    assert again.status_code == 409
    assert repository.get_expectation_snapshot(run_id).content_hash == digest
    verified = client.post(f"/api/runs/{run_id}/verify")
    assert verified.status_code == 200
    assert verified.json()["verification_status"] == "passed"
    assert verified.json()["verification"]["matching"] == 1
    assert client.get(f"/api/runs/{run_id}").json()["status"] == "migrated"


def test_only_eligible_records_are_transformed_and_one_record_counts_once(
    client: TestClient,
) -> None:
    body = patient_csv(
        patient_row("PAT-1", family_name="  Ng  ", administrative_sex=" female "),
        patient_row("PAT-1", administrative_sex="X"),
        patient_row(
            "PAT-2",
            administrative_sex="X",
            given_name="A" * 41,
            city="C" * 81,
        ),
    )
    created = client.post(
        "/api/runs",
        data={"name": "Mixed transform", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=body),
    ).json()
    started = client.post(f"/api/runs/{created['id']}/migrate").json()
    assert started["status"] == "migrated"
    assert started["metrics"]["readiness_rejected"] == 2
    assert started["metrics"]["transformation_rejected"] == 1
    assert started["metrics"]["blocked_at_load"] == 0
    assert started["metrics"]["loaded"] == 0
    assert started["metrics"]["records_read"] == 3
    snapshot = repository.get_expectation_snapshot(created["id"])
    assert snapshot is not None
    assert snapshot.records == ()
    assert snapshot.content_hash == hashlib.sha256(EMPTY_CANONICAL.encode("utf-8")).hexdigest()
    issues = client.get(f"/api/runs/{created['id']}/issues").json()["items"]
    transformation = [item for item in issues if item["phase"] == "transformation"]
    assert len(transformation) == 3
    assert {item["record_key"] for item in transformation} == {"PAT-2"}
    assert [item["check_id"] for item in transformation] == [
        "OUT-LEN-01",
        "OUT-LEN-01",
        "TRN-MAP-01",
    ]
    assert transformation[0]["source_value"] == "A" * 41
    assert "was not shortened" in transformation[0]["explanation"]
    source = repository.get_ingested_source(created["id"])
    assert source is not None
    assert source.records[0].field("family_name") == "  Ng  "
    assert source.records[0].field("administrative_sex") == " female "
    assert repository.list_readiness_eligibility(created["id"]) == (
        (1, False),
        (2, False),
        (3, True),
    )


def test_transformation_issues_page_and_a_note_still_saves(client: TestClient) -> None:
    body = patient_csv(
        patient_row("PAT-3", family_name=""),
        patient_row("PAT-4", administrative_sex="X", given_name="B" * 41),
    )
    created = client.post(
        "/api/runs",
        data={"name": "Pages", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=body),
    ).json()
    client.post(f"/api/runs/{created['id']}/migrate")
    offset = 0
    collected: list[dict] = []
    total = None
    while True:
        page = client.get(
            f"/api/runs/{created['id']}/issues",
            params={"limit": 1, "offset": offset},
        ).json()
        if total is None:
            total = page["total"]
        assert page["total"] == total
        assert len(page["items"]) == 1
        collected.extend(page["items"])
        offset += 1
        if offset >= total:
            break
    assert total == 3
    assert {item["phase"] for item in collected} == {"readiness", "transformation"}
    note_target = next(item for item in collected if item["phase"] == "transformation")
    saved = client.patch(
        f"/api/issues/{note_target['id']}",
        json={"note": "kept on the transformation issue", "resolution": "accepted"},
    )
    assert saved.status_code == 200
    reread = client.get(f"/api/issues/{note_target['id']}").json()
    assert reread["note"] == "kept on the transformation issue"
    assert reread["resolution"] == "accepted"
    assert reread["source_value"] == note_target["source_value"]


def test_snapshot_update_and_delete_do_not_change_the_stored_rows(
    client: TestClient,
) -> None:
    created = client.post(
        "/api/runs",
        data={"name": "Immutable", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=_normalized_upload()),
    ).json()
    client.post(f"/api/runs/{created['id']}/migrate")
    original = repository.get_expectation_snapshot(created["id"])
    assert original is not None
    with repository.transaction() as conn:
        updated = conn.execute(
            """
            UPDATE application.expectation_snapshots
            SET content_hash = %s
            WHERE run_id = %s
            """,
            ("0" * 64, created["id"]),
        )
        updated_record = conn.execute(
            """
            UPDATE application.expectation_records
            SET values = '[]'::jsonb
            WHERE run_id = %s
            """,
            (created["id"],),
        )
        deleted = conn.execute(
            "DELETE FROM application.expectation_snapshots WHERE run_id = %s",
            (created["id"],),
        )
    assert updated.rowcount == 0
    assert updated_record.rowcount == 0
    assert deleted.rowcount == 0
    stored = repository.get_expectation_snapshot(created["id"])
    assert stored == original


def test_append_after_commit_does_not_change_the_snapshot(client: TestClient) -> None:
    created = client.post(
        "/api/runs",
        data={"name": "No append", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=_normalized_upload()),
    ).json()
    client.post(f"/api/runs/{created['id']}/migrate")
    original = repository.get_expectation_snapshot(created["id"])
    assert original is not None
    with repository.transaction() as conn:
        inserted = conn.execute(
            """
            INSERT INTO application.expectation_records (
                run_id, position, record_number, source_line, values
            ) VALUES (%s, %s, %s, %s, %s::jsonb)
            """,
            (
                created["id"],
                1,
                2,
                3,
                '[{"name":"patient_ref","value":"PAT-EXTRA"}]',
            ),
        )
        count = conn.execute(
            """
            SELECT count(*) AS count
            FROM application.expectation_records
            WHERE run_id = %s
            """,
            (created["id"],),
        ).fetchone()
    assert inserted.rowcount == 0
    assert count["count"] == 1
    assert repository.get_expectation_snapshot(created["id"]) == original


def test_snapshot_read_fails_when_the_stored_hash_does_not_match(
    client: TestClient,
) -> None:
    created = client.post(
        "/api/runs",
        data={"name": "Bad hash", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=_normalized_upload()),
    ).json()
    stored_hash = "0" * 64
    with repository.transaction() as conn:
        conn.execute(
            """
            INSERT INTO application.expectation_snapshots (
                run_id, profile_id, profile_version, engine_version, content_hash,
                record_count
            ) VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (created["id"], "profile-patient-v1", "v1", ENGINE_VERSION, stored_hash, 1),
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
                '[{"name":"patient_ref","value":"PAT-1"}]',
            ),
        )
    with pytest.raises(ExpectationIntegrityError, match="stored content hash"):
        repository.get_expectation_snapshot(created["id"])
    with repository.transaction() as conn:
        row = conn.execute(
            """
            SELECT content_hash
            FROM application.expectation_snapshots
            WHERE run_id = %s
            """,
            (created["id"],),
        ).fetchone()
    assert row["content_hash"] == stored_hash


def test_failed_run_save_rolls_back_the_snapshot(client: TestClient, monkeypatch) -> None:
    created = client.post(
        "/api/runs",
        data={"name": "Rollback transform", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=_normalized_upload()),
    ).json()

    def fail(conn, run) -> None:
        raise RuntimeError("save failed")

    monkeypatch.setattr(repository, "save_run", fail)
    from app.operations import migrate

    with pytest.raises(RuntimeError, match="save failed"):
        migrate(created["id"])
    kept = client.get(f"/api/runs/{created['id']}").json()
    assert kept["status"] == "ready-to-migrate"
    assert kept["metrics"]["loaded"] == 0
    assert kept["metrics"]["transformation_rejected"] == 0
    assert repository.get_expectation_snapshot(created["id"]) is None
    assert client.get(f"/api/runs/{created['id']}/issues").json()["total"] == 0


def test_snapshot_survives_a_new_process(client: TestClient) -> None:
    created = client.post(
        "/api/runs",
        data={"name": "Restart transform", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=_normalized_upload()),
    ).json()
    assert client.post(f"/api/runs/{created['id']}/migrate").status_code == 200
    digest = hashlib.sha256(CANONICAL.encode("utf-8")).hexdigest()
    env = os.environ.copy()
    env["PYTHONPATH"] = str(BACKEND_DIR) + os.pathsep + env.get("PYTHONPATH", "")
    script = """
import json, sys
from app.repository import repository

run_id = sys.argv[1]
run = repository.get_run(run_id)
snapshot = repository.get_expectation_snapshot(run_id)
source = repository.get_ingested_source(run_id)
with repository.transaction() as conn:
    target = conn.execute(
        '''
        SELECT family_name, given_name, administrative_sex, middle_name, city
        FROM target.patients
        WHERE migration_run_id = %s
        ''',
        (run_id,),
    ).fetchone()
print(json.dumps({
    "status": None if run is None else run.status.value,
    "loaded": None if run is None else run.metrics.loaded,
    "hash": None if snapshot is None else snapshot.content_hash,
    "profile_version": None if snapshot is None else snapshot.profile_version,
    "engine_version": None if snapshot is None else snapshot.engine_version,
    "given_name": None if source is None else source.records[0].field("given_name"),
    "sex": None if source is None else source.records[0].field("administrative_sex"),
    "target_given": None if snapshot is None else snapshot.records[0].values[2][1],
    "record_count": None if snapshot is None else len(snapshot.records),
    "stored_family": None if target is None else target["family_name"],
    "stored_given": None if target is None else target["given_name"],
    "stored_sex": None if target is None else target["administrative_sex"],
    "stored_middle": None if target is None else target["middle_name"],
    "stored_city": None if target is None else target["city"],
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
    assert payload["status"] == "migrated"
    assert payload["loaded"] == 1
    assert payload["hash"] == digest
    assert payload["profile_version"] == "v1"
    assert payload["engine_version"] == ENGINE_VERSION
    assert payload["given_name"] == "Ada  Lin"
    assert payload["sex"] == " female "
    assert payload["target_given"] == "Ada  Lin"
    assert payload["record_count"] == 1
    assert payload["stored_family"] == "Ng"
    assert payload["stored_given"] == "Ada  Lin"
    assert payload["stored_sex"] == "F"
    assert payload["stored_middle"] is None
    assert payload["stored_city"] == "Example City"


def test_fixture_migration_still_loads_and_stores_no_snapshot(client: TestClient) -> None:
    fixture = next(item for item in RUNS if item.id == "run-1039")
    assert fixture.status is RunStatus.READY_TO_MIGRATE
    migrated = client.post("/api/runs/run-1039/migrate")
    assert migrated.status_code == 200
    body = migrated.json()
    assert body["status"] == "migrated"
    assert body["metrics"]["loaded"] == 79
    assert repository.get_expectation_snapshot("run-1039") is None
    assert repository.get_ingested_source("run-1039") is None
