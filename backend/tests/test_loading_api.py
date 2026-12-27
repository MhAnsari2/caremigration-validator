"""Target loading from the stored expectation snapshot."""

import json
import os
import subprocess
import sys
import threading
import time
from datetime import date
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import destination, operations
from app.destination import PATIENT_FIELDS, TargetConstraintRefusal
from app.expectation import ExpectationRecord, ExpectationSnapshot, build_snapshot
from app.fixtures import ENGINE_VERSION, MAX_ROWS, PATIENT_PROFILE, RUNS
from app.models import RunStatus
from app.repository import repository
from samples import csv_upload, patient_csv, patient_row

BACKEND_DIR = Path(__file__).resolve().parents[1]

# Handwritten destination values for the normalized one-row upload.
# These are not taken from the loader's reported count.
HANDWRITTEN_ROW = {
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


def _snapshot(records: tuple[ExpectationRecord, ...], **versions: str) -> ExpectationSnapshot:
    return build_snapshot(
        profile_id=versions.get("profile_id", PATIENT_PROFILE.id),
        profile_version=versions.get("profile_version", PATIENT_PROFILE.version),
        engine_version=versions.get("engine_version", ENGINE_VERSION),
        records=records,
    )


def _record(number: int, **overrides: str | None) -> ExpectationRecord:
    return ExpectationRecord(
        record_number=number,
        source_line=number + 1,
        values=_pairs(**overrides),
    )


def _create(client: TestClient, name: str, body: bytes) -> dict:
    response = client.post(
        "/api/runs",
        data={"name": name, "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=body),
    )
    assert response.status_code == 201
    return response.json()


def _target_rows(run_id: str) -> list[dict]:
    with repository.transaction() as conn:
        return conn.execute(
            """
            SELECT migration_run_id, patient_ref, family_name, given_name, middle_name,
                   date_of_birth, administrative_sex, postal_code, city, phone_number
            FROM target.patients
            WHERE migration_run_id = %s
            ORDER BY patient_ref, family_name
            """,
            (run_id,),
        ).fetchall()


def _store_transformed(
    run_id: str,
    snapshot: ExpectationSnapshot,
    *,
    records_read: int,
    readiness_rejected: int = 0,
    transformation_rejected: int = 0,
) -> None:
    with repository.transaction() as conn:
        repository.insert_expectation_snapshot(conn, run_id, snapshot)
        conn.execute(
            """
            UPDATE application.runs
            SET status = 'transformed',
                records_read = %s,
                readiness_rejected = %s,
                transformation_rejected = %s,
                blocked_at_load = 0,
                loaded = 0
            WHERE id = %s
            """,
            (records_read, readiness_rejected, transformation_rejected, run_id),
        )


def test_successful_load_matches_handwritten_target_values(client: TestClient) -> None:
    created = _create(client, "Load one", _normalized_upload())
    started = client.post(f"/api/runs/{created['id']}/migrate")
    assert started.status_code == 200
    body = started.json()
    assert body["status"] == "migrated"
    assert body["verification_available"] is True
    assert body["verification_mode"] == "independent"
    assert body["metrics"]["loaded"] == 1
    assert body["metrics"]["blocked_at_load"] == 0
    assert body["metrics"]["records_read"] == (
        body["metrics"]["readiness_rejected"]
        + body["metrics"]["transformation_rejected"]
        + body["metrics"]["blocked_at_load"]
        + body["metrics"]["loaded"]
    )
    rows = _target_rows(created["id"])
    assert len(rows) == 1
    stored = dict(rows[0])
    assert stored.pop("migration_run_id") == created["id"]
    assert stored == HANDWRITTEN_ROW
    verified = client.post(f"/api/runs/{created['id']}/verify")
    assert verified.status_code == 200
    assert verified.json()["verification_status"] == "passed"
    assert verified.json()["verification"]["matching"] == 1


def test_constraint_violations_block_only_the_refused_records(client: TestClient) -> None:
    created = _create(client, "Mixed load", patient_csv(patient_row("PAT-SEED")))
    records = (
        _record(1, patient_ref="PAT-OK", given_name="Ada  Lin", city="Example City"),
        _record(2, patient_ref="PAT-SEX", administrative_sex="X"),
        _record(3, patient_ref="PAT-LONG", family_name="A" * 81),
        _record(4, patient_ref="PAT-DATE", date_of_birth="2020-02-31"),
        _record(5, patient_ref="PAT-OK", city="Should Not Replace"),
        _record(6, patient_ref="PAT-EMPTY", postal_code=""),
        _record(7, patient_ref="PAT-NULL", family_name=None),
        _record(8, patient_ref="PAT-OK2", city="Other City", phone_number="111"),
    )
    snapshot = _snapshot(records)
    _store_transformed(created["id"], snapshot, records_read=len(records))
    started = client.post(f"/api/runs/{created['id']}/migrate")
    assert started.status_code == 200
    body = started.json()
    assert body["status"] == "migrated"
    assert body["metrics"] == {
        "records_read": 8,
        "readiness_rejected": 0,
        "transformation_rejected": 0,
        "blocked_at_load": 6,
        "loaded": 2,
    }
    rows = _target_rows(created["id"])
    assert [row["patient_ref"] for row in rows] == ["PAT-OK", "PAT-OK2"]
    ok = next(row for row in rows if row["patient_ref"] == "PAT-OK")
    assert ok["family_name"] == "Ng"
    assert ok["given_name"] == "Ada  Lin"
    assert ok["city"] == "Example City"
    assert ok["date_of_birth"] == date(1984, 3, 2)
    assert ok["administrative_sex"] == "F"
    assert ok["middle_name"] is None
    other = next(row for row in rows if row["patient_ref"] == "PAT-OK2")
    assert other["city"] == "Other City"
    assert other["phone_number"] == "111"
    issues = client.get(
        f"/api/runs/{created['id']}/issues",
        params={"phase": "loading"},
    ).json()["items"]
    assert [item["record_key"] for item in issues] == [
        "PAT-DATE",
        "PAT-EMPTY",
        "PAT-LONG",
        "PAT-NULL",
        "PAT-OK",
        "PAT-SEX",
    ]
    by_key = {item["record_key"]: item for item in issues}
    duplicate = next(
        item for item in issues if item["record_key"] == "PAT-OK"
    )
    assert duplicate["database_constraint"] == "patients_run_business_key"
    assert duplicate["attempted_value"] == "PAT-OK"
    assert duplicate["field"] == "patient_ref"
    assert by_key["PAT-SEX"]["database_constraint"] == "patients_administrative_sex_allowed"
    assert by_key["PAT-SEX"]["attempted_value"] == "X"
    assert by_key["PAT-SEX"]["field"] == "administrative_sex"
    assert by_key["PAT-LONG"]["database_constraint"] == "patients_family_name_length"
    assert by_key["PAT-LONG"]["attempted_value"] == "A" * 81
    assert by_key["PAT-DATE"]["database_constraint"] == "date"
    assert by_key["PAT-DATE"]["attempted_value"] == "2020-02-31"
    assert by_key["PAT-DATE"]["field"] == "date_of_birth"
    assert by_key["PAT-EMPTY"]["database_constraint"] == "patients_postal_code_length"
    assert by_key["PAT-EMPTY"]["attempted_value"] == ""
    assert by_key["PAT-NULL"]["database_constraint"] == "patients_family_name_required"
    assert by_key["PAT-NULL"]["attempted_value"] == "null"
    assert repository.get_expectation_snapshot(created["id"]) == snapshot
    detail = client.get(f"/api/issues/{by_key['PAT-SEX']['id']}").json()
    assert detail["database_constraint"] == "patients_administrative_sex_allowed"
    assert "Record 2" in detail["explanation"]


def test_recognized_refusals_name_the_field_and_constraint(client: TestClient) -> None:
    created = _create(client, "Named refusals", patient_csv(patient_row("PAT-SEED")))
    run_id = created["id"]
    with repository.transaction() as conn:
        destination.insert_patient(conn, run_id, _pairs(patient_ref="PAT-OK"))
        with pytest.raises(TargetConstraintRefusal) as sex:
            destination.insert_patient(
                conn, run_id, _pairs(patient_ref="PAT-SEX", administrative_sex="X")
            )
        with pytest.raises(TargetConstraintRefusal) as missing:
            destination.insert_patient(
                conn, run_id, _pairs(patient_ref="PAT-NULL", family_name=None)
            )
        with pytest.raises(TargetConstraintRefusal) as impossible:
            destination.insert_patient(
                conn,
                run_id,
                _pairs(patient_ref="PAT-DATE", date_of_birth="2020-02-31", city="2020-02-31"),
            )
        with pytest.raises(TargetConstraintRefusal) as unparsed:
            destination.insert_patient(
                conn, run_id, _pairs(patient_ref="PAT-TEXT", date_of_birth="not-a-date")
            )
        with pytest.raises(TargetConstraintRefusal) as duplicate:
            destination.insert_patient(
                conn, run_id, _pairs(patient_ref="PAT-OK", city="Should Not Replace")
            )
    assert sex.value.constraint == "patients_administrative_sex_allowed"
    assert sex.value.field == "administrative_sex"
    assert sex.value.attempted_value == "X"
    assert missing.value.constraint == "patients_family_name_required"
    assert missing.value.field == "family_name"
    assert missing.value.attempted_value == "null"
    assert impossible.value.constraint == "date"
    assert impossible.value.field == "date_of_birth"
    assert impossible.value.attempted_value == "2020-02-31"
    assert unparsed.value.constraint == "date"
    assert unparsed.value.field == "date_of_birth"
    assert unparsed.value.attempted_value == "not-a-date"
    assert duplicate.value.constraint == "patients_run_business_key"
    assert duplicate.value.field == "patient_ref"
    assert duplicate.value.attempted_value == "PAT-OK"
    rows = _target_rows(run_id)
    assert [row["patient_ref"] for row in rows] == ["PAT-OK"]
    assert rows[0]["city"] == "Example City"


class _StatementInstead:
    """Run another statement in place of the patient insert. The savepoint stays real."""

    def __init__(self, conn, statement: str) -> None:
        self._conn = conn
        self._statement = statement

    def execute(self, query, params=None):
        if isinstance(query, str) and "INSERT INTO target.patients" in query:
            return self._conn.execute(self._statement)
        return self._conn.execute(query, params)

    def transaction(self, *args, **kwargs):
        return self._conn.transaction(*args, **kwargs)


def test_an_unidentified_date_error_is_not_attributed_to_date_of_birth(
    client: TestClient,
) -> None:
    created = _create(client, "Unidentified date", patient_csv(patient_row("PAT-SEED")))
    values = _pairs(patient_ref="PAT-OTHER", date_of_birth="1984-03-02", city="2020-02-31")
    with repository.transaction() as conn:
        with pytest.raises(psycopg.errors.DatetimeFieldOverflow):
            destination.insert_patient(
                _StatementInstead(conn, "SELECT '2020-02-31'::date"),
                created["id"],
                values,
            )
    assert _target_rows(created["id"]) == []


def test_an_unrecognized_constraint_propagates(client: TestClient) -> None:
    created = _create(client, "Unknown constraint", patient_csv(patient_row("PAT-SEED")))
    with repository.transaction() as conn:
        conn.execute(
            """
            ALTER TABLE target.patients
            DROP CONSTRAINT IF EXISTS patients_probe_unexpected
            """
        )
        conn.execute(
            """
            ALTER TABLE target.patients
            ADD CONSTRAINT patients_probe_unexpected CHECK (city <> 'BLOCK')
            """
        )
        try:
            with pytest.raises(psycopg.errors.CheckViolation) as caught:
                destination.insert_patient(
                    conn, created["id"], _pairs(patient_ref="PAT-BLOCK", city="BLOCK")
                )
            assert caught.value.diag.constraint_name == "patients_probe_unexpected"
        finally:
            conn.execute(
                """
                ALTER TABLE target.patients
                DROP CONSTRAINT IF EXISTS patients_probe_unexpected
                """
            )
    assert _target_rows(created["id"]) == []


def test_an_unexpected_database_error_rolls_back_the_load(
    client: TestClient, monkeypatch
) -> None:
    created = _create(client, "Database rollback", patient_csv(patient_row("PAT-7")))
    snapshot = _snapshot(
        (
            _record(1, patient_ref="PAT-A", family_name="Alpha"),
            _record(2, patient_ref="PAT-B", family_name="Beta"),
        )
    )
    _store_transformed(created["id"], snapshot, records_read=2)
    original = destination.insert_patient
    seen = {"count": 0}

    def fail_second(conn, migration_run_id, values):
        seen["count"] += 1
        target = conn
        if seen["count"] == 2:
            target = _StatementInstead(conn, "SELECT 1/0")
        return original(target, migration_run_id, values)

    monkeypatch.setattr(destination, "insert_patient", fail_second)
    with pytest.raises(psycopg.errors.DivisionByZero):
        operations.migrate(created["id"])
    assert _target_rows(created["id"]) == []
    kept = client.get(f"/api/runs/{created['id']}").json()
    assert kept["status"] == "transformed"
    assert kept["metrics"]["loaded"] == 0
    assert kept["metrics"]["blocked_at_load"] == 0
    assert kept["metrics"]["records_read"] == 2
    assert client.get(
        f"/api/runs/{created['id']}/issues", params={"phase": "loading"}
    ).json()["total"] == 0
    assert repository.get_expectation_snapshot(created["id"]) == snapshot


def test_empty_snapshot_migrates_without_destination_rows(client: TestClient) -> None:
    created = _create(
        client,
        "Nothing to load",
        patient_csv(patient_row("PAT-X", administrative_sex="X")),
    )
    started = client.post(f"/api/runs/{created['id']}/migrate").json()
    assert started["status"] == "migrated"
    assert started["metrics"] == {
        "records_read": 1,
        "readiness_rejected": 0,
        "transformation_rejected": 1,
        "blocked_at_load": 0,
        "loaded": 0,
    }
    assert _target_rows(created["id"]) == []
    snapshot = repository.get_expectation_snapshot(created["id"])
    assert snapshot is not None
    assert snapshot.records == ()


def test_a_second_request_does_not_overwrite(client: TestClient) -> None:
    created = _create(client, "Once", _normalized_upload())
    assert client.post(f"/api/runs/{created['id']}/migrate").status_code == 200
    before = _target_rows(created["id"])
    snapshot = repository.get_expectation_snapshot(created["id"])
    again = client.post(f"/api/runs/{created['id']}/migrate")
    assert again.status_code == 409
    assert _target_rows(created["id"]) == before
    assert repository.get_expectation_snapshot(created["id"]) == snapshot
    kept = client.get(f"/api/runs/{created['id']}").json()
    assert kept["status"] == "migrated"
    assert kept["metrics"]["loaded"] == 1


def test_overlapping_requests_write_one_row(client: TestClient, monkeypatch) -> None:
    created = _create(client, "Overlap", _normalized_upload())
    run_id = created["id"]
    entered = threading.Event()
    release = threading.Event()
    original = destination.insert_patient

    def blocking(conn, migration_run_id, values):
        if not entered.is_set():
            entered.set()
            assert release.wait(timeout=10)
        return original(conn, migration_run_id, values)

    monkeypatch.setattr(destination, "insert_patient", blocking)
    results: dict[str, str] = {}

    def run(name: str) -> None:
        try:
            results[name] = operations.migrate(run_id).status.value
        except Exception as exc:
            results[name] = f"{type(exc).__name__}: {exc}"

    first = threading.Thread(target=run, args=("first",))
    second = threading.Thread(target=run, args=("second",))
    first.start()
    assert entered.wait(timeout=10)
    second.start()
    deadline = time.time() + 2
    while time.time() < deadline and "second" not in results:
        time.sleep(0.05)
    assert second.is_alive()
    assert "second" not in results
    release.set()
    first.join(timeout=10)
    second.join(timeout=10)
    assert results["first"] == "migrated"
    assert results["second"].startswith("ConflictError")
    assert len(_target_rows(run_id)) == 1
    assert _target_rows(run_id)[0]["family_name"] == "Ng"


def test_the_same_business_key_loads_in_two_runs(client: TestClient) -> None:
    first = _create(client, "Run A", patient_csv(patient_row("PAT-SAME", city="Alpha")))
    second = _create(client, "Run B", patient_csv(patient_row("PAT-SAME", city="Beta")))
    assert client.post(f"/api/runs/{first['id']}/migrate").status_code == 200
    assert client.post(f"/api/runs/{second['id']}/migrate").status_code == 200
    left = _target_rows(first["id"])
    right = _target_rows(second["id"])
    assert len(left) == 1 and len(right) == 1
    assert left[0]["patient_ref"] == right[0]["patient_ref"] == "PAT-SAME"
    assert left[0]["city"] == "Alpha"
    assert right[0]["city"] == "Beta"
    assert left[0]["migration_run_id"] != right[0]["migration_run_id"]


def test_a_corrupt_snapshot_loads_nothing(client: TestClient) -> None:
    created = _create(client, "Bad hash", patient_csv(patient_row("PAT-7")))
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
            SET status = 'transformed'
            WHERE id = %s
            """,
            (created["id"],),
        )
    refused = client.post(f"/api/runs/{created['id']}/migrate")
    assert refused.status_code == 409
    assert "content hash" in refused.json()["detail"]
    assert _target_rows(created["id"]) == []
    kept = client.get(f"/api/runs/{created['id']}").json()
    assert kept["status"] == "transformed"
    assert kept["metrics"]["loaded"] == 0
    with repository.transaction() as conn:
        stored_hash = conn.execute(
            """
            SELECT content_hash
            FROM application.expectation_snapshots
            WHERE run_id = %s
            """,
            (created["id"],),
        ).fetchone()["content_hash"]
    assert stored_hash == bad_hash


def test_version_and_count_mismatches_load_nothing(client: TestClient) -> None:
    created = _create(client, "Wrong version", patient_csv(patient_row("PAT-7")))
    snapshot = _snapshot((_record(1, patient_ref="PAT-7"),), profile_version="v9")
    _store_transformed(created["id"], snapshot, records_read=1)
    refused = client.post(f"/api/runs/{created['id']}/migrate")
    assert refused.status_code == 409
    assert "profile and engine version" in refused.json()["detail"]
    assert _target_rows(created["id"]) == []
    assert client.get(f"/api/runs/{created['id']}").json()["status"] == "transformed"
    assert repository.get_expectation_snapshot(created["id"]) == snapshot

    counted = _create(client, "Wrong count", patient_csv(patient_row("PAT-8")))
    empty = _snapshot(())
    _store_transformed(counted["id"], empty, records_read=1, transformation_rejected=0)
    refused_count = client.post(f"/api/runs/{counted['id']}/migrate")
    assert refused_count.status_code == 409
    assert "number of records" in refused_count.json()["detail"]
    assert _target_rows(counted["id"]) == []
    assert client.get(f"/api/runs/{counted['id']}").json()["status"] == "transformed"


def test_an_existing_transformed_run_loads_the_snapshot_not_the_source(
    client: TestClient, monkeypatch
) -> None:
    created = _create(client, "Already transformed", patient_csv(patient_row("PAT-7")))
    snapshot = _snapshot(
        (
            _record(
                1,
                patient_ref="PAT-7",
                family_name="SnapshotName",
                given_name="Ada  Lin",
                city="Kept City",
            ),
        )
    )
    _store_transformed(created["id"], snapshot, records_read=1)
    source = repository.get_ingested_source(created["id"])
    assert source is not None
    record = source.records[0]
    mutated = [
        {
            "name": item.name,
            "value": "Mutated" if item.name == "family_name" else item.value,
            "column_index": item.column_index,
        }
        for item in record.values
    ]
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE application.source_records
            SET fields = %s::jsonb
            WHERE run_id = %s AND record_number = 1
            """,
            (json.dumps(mutated), created["id"]),
        )

    def fail_transform(*_args, **_kwargs):
        raise AssertionError("transformation ran during loading")

    monkeypatch.setattr(operations, "evaluate_transformation", fail_transform)
    started = client.post(f"/api/runs/{created['id']}/migrate")
    assert started.status_code == 200
    assert started.json()["metrics"]["loaded"] == 1
    rows = _target_rows(created["id"])
    assert rows[0]["family_name"] == "SnapshotName"
    assert rows[0]["given_name"] == "Ada  Lin"
    assert rows[0]["city"] == "Kept City"
    assert rows[0]["administrative_sex"] == "F"
    reread = repository.get_ingested_source(created["id"])
    assert reread is not None
    assert reread.records[0].field("family_name") == "Mutated"
    assert repository.get_expectation_snapshot(created["id"]) == snapshot


def test_existing_destination_rows_are_left_unchanged(client: TestClient) -> None:
    created = _create(client, "Already loaded", patient_csv(patient_row("PAT-7")))
    snapshot = _snapshot((_record(1, patient_ref="PAT-7", family_name="Replacement"),))
    _store_transformed(created["id"], snapshot, records_read=1)
    with repository.transaction() as conn:
        conn.execute(
            """
            INSERT INTO target.patients (
                migration_run_id, patient_ref, family_name, given_name, middle_name,
                date_of_birth, administrative_sex, postal_code, city, phone_number
            ) VALUES (%s, %s, %s, %s, NULL, %s, %s, NULL, %s, %s)
            """,
            (created["id"], "PAT-7", "Original", "Ada", "1984-03-02", "F", "Example City", "000"),
        )
    refused = client.post(f"/api/runs/{created['id']}/migrate")
    assert refused.status_code == 409
    assert "left unchanged" in refused.json()["detail"]
    rows = _target_rows(created["id"])
    assert len(rows) == 1
    assert rows[0]["family_name"] == "Original"
    assert rows[0]["city"] == "Example City"
    assert client.get(f"/api/runs/{created['id']}").json()["status"] == "transformed"
    assert repository.get_expectation_snapshot(created["id"]) == snapshot


def test_an_unexpected_failure_rolls_back_and_a_later_load_succeeds(
    client: TestClient, monkeypatch
) -> None:
    created = _create(client, "Rollback", patient_csv(patient_row("PAT-7")))
    snapshot = _snapshot(
        (
            _record(1, patient_ref="PAT-A", family_name="Alpha"),
            _record(2, patient_ref="PAT-B", family_name="Beta"),
        )
    )
    _store_transformed(created["id"], snapshot, records_read=2)
    calls = {"count": 0}
    original = destination.insert_patient

    def fail_second(conn, migration_run_id, values):
        calls["count"] += 1
        if calls["count"] == 2:
            raise RuntimeError("destination unavailable")
        return original(conn, migration_run_id, values)

    monkeypatch.setattr(destination, "insert_patient", fail_second)
    with pytest.raises(RuntimeError, match="destination unavailable"):
        operations.migrate(created["id"])
    assert _target_rows(created["id"]) == []
    kept = client.get(f"/api/runs/{created['id']}").json()
    assert kept["status"] == "transformed"
    assert kept["metrics"]["loaded"] == 0
    assert client.get(f"/api/runs/{created['id']}/issues", params={"phase": "loading"}).json()[
        "total"
    ] == 0
    assert repository.get_expectation_snapshot(created["id"]) == snapshot
    monkeypatch.setattr(destination, "insert_patient", original)
    recovered = operations.migrate(created["id"])
    assert recovered.status is RunStatus.MIGRATED
    assert recovered.metrics.loaded == 2
    assert recovered.metrics.blocked_at_load == 0
    rows = _target_rows(created["id"])
    assert {row["patient_ref"]: row["family_name"] for row in rows} == {
        "PAT-A": "Alpha",
        "PAT-B": "Beta",
    }


def test_migrated_is_not_visible_when_saving_the_result_fails(
    client: TestClient, monkeypatch
) -> None:
    created = _create(client, "Commit", patient_csv(patient_row("PAT-7")))
    snapshot = _snapshot((_record(1, patient_ref="PAT-7", family_name="Ng"),))
    _store_transformed(created["id"], snapshot, records_read=1)
    original = repository.save_run

    def fail_after_status(conn, run):
        original(conn, run)
        if run.status is RunStatus.MIGRATED:
            raise RuntimeError("result save failed")

    monkeypatch.setattr(repository, "save_run", fail_after_status)
    with pytest.raises(RuntimeError, match="result save failed"):
        operations.migrate(created["id"])
    assert _target_rows(created["id"]) == []
    kept = client.get(f"/api/runs/{created['id']}").json()
    assert kept["status"] == "transformed"
    assert kept["metrics"]["loaded"] == 0
    assert repository.get_expectation_snapshot(created["id"]) == snapshot


def test_a_rolled_back_load_stays_rolled_back_in_a_new_process(client: TestClient, monkeypatch) -> None:
    created = _create(client, "Restart", patient_csv(patient_row("PAT-7")))
    snapshot = _snapshot((_record(1, patient_ref="PAT-7", family_name="Ng"),))
    _store_transformed(created["id"], snapshot, records_read=1)

    def fail(_conn, _run_id, _values):
        raise RuntimeError("destination unavailable")

    monkeypatch.setattr(destination, "insert_patient", fail)
    with pytest.raises(RuntimeError, match="destination unavailable"):
        operations.migrate(created["id"])
    env = os.environ.copy()
    env["PYTHONPATH"] = str(BACKEND_DIR) + os.pathsep + env.get("PYTHONPATH", "")
    script = """
import json, sys
from app.repository import repository

run_id = sys.argv[1]
run = repository.get_run(run_id)
with repository.transaction() as conn:
    count = conn.execute(
        "SELECT count(*) AS count FROM target.patients WHERE migration_run_id = %s",
        (run_id,),
    ).fetchone()["count"]
print(json.dumps({
    "status": None if run is None else run.status.value,
    "loaded": None if run is None else run.metrics.loaded,
    "rows": count,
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
    assert payload == {"status": "transformed", "loaded": 0, "rows": 0}


def test_fixture_migration_does_not_write_the_destination(client: TestClient) -> None:
    fixture = next(item for item in RUNS if item.id == "run-1039")
    assert fixture.status is RunStatus.READY_TO_MIGRATE
    migrated = client.post("/api/runs/run-1039/migrate")
    assert migrated.status_code == 200
    body = migrated.json()
    assert body["status"] == "migrated"
    assert body["metrics"]["loaded"] == 79
    assert body["verification_available"] is True
    assert body["verification_mode"] == "demonstration"
    assert _target_rows("run-1039") == []
    verified = client.post("/api/runs/run-1039/verify")
    assert verified.status_code == 200
    assert verified.json()["verification_status"] == "passed"


def test_maximum_dataset_matches_handwritten_rows(client: TestClient) -> None:
    assert MAX_ROWS == 10_000
    rows = []
    for index in range(MAX_ROWS):
        if index == 0:
            rows.append(
                patient_row(
                    "P0000",
                    family_name="  Ng  ",
                    given_name="Ada  Lin",
                    middle_name="   ",
                    administrative_sex=" female ",
                    postal_code="",
                    city="  Example City  ",
                    phone_number=" 000-000-0000 ",
                )
            )
        else:
            rows.append(
                patient_row(
                    f"P{index:04d}",
                    family_name=f"Family{index}",
                    given_name="Ada",
                    middle_name="",
                    postal_code="",
                )
            )
    created = _create(client, "Maximum", patient_csv(*rows))
    started = client.post(f"/api/runs/{created['id']}/migrate")
    assert started.status_code == 200
    body = started.json()
    assert body["metrics"] == {
        "records_read": 10_000,
        "readiness_rejected": 0,
        "transformation_rejected": 0,
        "blocked_at_load": 0,
        "loaded": 10_000,
    }
    stored = _target_rows(created["id"])
    assert len(stored) == 10_000
    by_ref = {row["patient_ref"]: row for row in stored}
    assert set(by_ref) == {f"P{index:04d}" for index in range(10_000)}
    first = by_ref["P0000"]
    assert first["migration_run_id"] == created["id"]
    assert first["family_name"] == "Ng"
    assert first["given_name"] == "Ada  Lin"
    assert first["middle_name"] is None
    assert first["date_of_birth"] == date(1984, 3, 2)
    assert first["administrative_sex"] == "F"
    assert first["postal_code"] is None
    assert first["city"] == "Example City"
    assert first["phone_number"] == "000-000-0000"
    for index in range(1, 10_000):
        row = by_ref[f"P{index:04d}"]
        assert row["migration_run_id"] == created["id"]
        assert row["family_name"] == f"Family{index}"
        assert row["given_name"] == "Ada"
        assert row["middle_name"] is None
        assert row["date_of_birth"] == date(1984, 3, 2)
        assert row["administrative_sex"] == "F"
        assert row["postal_code"] is None
        assert row["city"] == "Example City"
        assert row["phone_number"] == "000-000-0000"
