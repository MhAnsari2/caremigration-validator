"""Readiness outcomes through the API and the database."""

import pytest
from fastapi.testclient import TestClient

from app.fixtures import PATIENT_PROFILE, RUNS
from app.ingestion import IngestionLimits, ingest_csv
from app.models import (
    MigrationMetrics,
    RunStatus,
    VerificationStatus,
)
from app.operations import create_run
from app.profiles import find_profile
from app.readiness import evaluate_readiness
from app.repository import repository
from samples import csv_upload, patient_csv, patient_row


def _pages(client: TestClient, run_id: str, limit: int) -> list[dict]:
    offset = 0
    collected: list[dict] = []
    total: int | None = None
    while True:
        response = client.get(
            f"/api/runs/{run_id}/issues",
            params={"limit": limit, "offset": offset},
        )
        assert response.status_code == 200
        body = response.json()
        if total is None:
            total = body["total"]
        else:
            assert body["total"] == total
        assert body["limit"] == limit
        assert body["offset"] == offset
        expected_len = min(limit, total - offset)
        assert len(body["items"]) == expected_len
        collected.extend(body["items"])
        offset += limit
        if offset >= total:
            break
    assert total is not None
    assert len(collected) == total
    assert len({item["id"] for item in collected}) == total
    return collected


def test_ready_records_are_transformed_and_loaded(
    client: TestClient,
) -> None:
    body = patient_csv(
        patient_row(
            "PAT-9101",
            given_name="  Alexandria-Constantina-Marie-Elisabeth  ",
            administrative_sex="X",
            middle_name="",
        ),
        patient_row("PAT-9102", administrative_sex="female"),
    )
    response = client.post(
        "/api/runs",
        data={"name": "All valid", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=body),
    )
    assert response.status_code == 201
    run = response.json()
    assert run["status"] == "ready-to-migrate"
    assert run["metrics"]["records_read"] == 2
    assert run["metrics"]["readiness_rejected"] == 0
    issues = client.get(f"/api/runs/{run['id']}/issues").json()
    assert issues["total"] == 0
    assert repository.list_readiness_eligibility(run["id"]) == ((1, True), (2, True))
    started = client.post(f"/api/runs/{run['id']}/migrate")
    assert started.status_code == 200
    migrated = started.json()
    assert migrated["status"] == "migrated"
    assert migrated["metrics"]["loaded"] == 1
    assert migrated["metrics"]["transformation_rejected"] == 1
    assert migrated["metrics"]["blocked_at_load"] == 0
    assert migrated["metrics"]["records_read"] == 2
    assert migrated["verification_status"] == "not-run"
    assert migrated["verification_available"] is True
    assert migrated["verification_mode"] == "independent"
    verified = client.post(f"/api/runs/{run['id']}/verify")
    assert verified.status_code == 200
    assert verified.json()["verification_status"] == "passed"
    assert verified.json()["verification"]["expected_records"] == 1
    assert verified.json()["verification"]["matching"] == 1
    kept = client.get(f"/api/runs/{run['id']}").json()
    assert kept["status"] == "migrated"
    assert kept["verification_status"] == "passed"
    assert kept["metrics"]["loaded"] == 1


def test_mixed_records_count_a_record_once_and_keep_its_source_values(
    client: TestClient,
) -> None:
    rows = (
        patient_row(
            "PAT-1",
            family_name="",
            date_of_birth="1980-00-00",
            given_name="  Lin  ",
        ),
        patient_row("PAT-1", administrative_sex="X"),
        patient_row("PAT-2", administrative_sex="female"),
    )
    body = patient_csv(*rows)
    response = client.post(
        "/api/runs",
        data={"name": "Mixed validity", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=body),
    )
    run = response.json()
    assert run["status"] == "ready-to-migrate"
    assert run["metrics"] == {
        "records_read": 3,
        "readiness_rejected": 2,
        "transformation_rejected": 0,
        "blocked_at_load": 0,
        "loaded": 0,
    }
    stored = repository.get_ingested_source(run["id"])
    assert stored is not None
    assert stored.records[0].field("family_name") == ""
    assert stored.records[0].field("given_name") == "  Lin  "
    assert stored.records[0].field("date_of_birth") == "1980-00-00"
    assert stored.records[1].field("administrative_sex") == "X"
    profile = find_profile(PATIENT_PROFILE.id)
    assert profile is not None
    expected = evaluate_readiness(stored.records, profile.readiness)
    assert expected.records_rejected == 2
    assert len(expected.issues) == 4
    pages = _pages(client, run["id"], limit=2)
    assert len(pages) == 4
    assert [(item["check_id"], item["field"], item["source_value"]) for item in pages] == [
        (issue.check_id, issue.field, issue.source_value)
        for issue in sorted(
            expected.issues,
            key=lambda issue: (issue.record_key, issue.check_id, issue.record_number),
        )
    ]
    assert repository.list_readiness_eligibility(run["id"]) == (
        (1, False),
        (2, False),
        (3, True),
    )


def test_all_invalid_records_block_the_run(client: TestClient) -> None:
    body = patient_csv(
        patient_row("PAT-9201", family_name=""),
        patient_row("PAT-9202", family_name=" "),
    )
    response = client.post(
        "/api/runs",
        data={"name": "All invalid", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=body),
    )
    run = response.json()
    assert run["status"] == "readiness-blocked"
    assert run["metrics"]["records_read"] == run["metrics"]["readiness_rejected"] == 2
    assert run["metrics"]["loaded"] == 0
    issues = client.get(f"/api/runs/{run['id']}/issues").json()
    assert issues["total"] == 2
    assert {item["check_id"] for item in issues["items"]} == {"RDY-REQ-01"}
    assert [item["source_value"] for item in issues["items"]] == ["", " "]
    refused = client.post(f"/api/runs/{run['id']}/migrate")
    assert refused.status_code == 409
    assert refused.json()["detail"] == (
        "Migration can only start from a ready-to-migrate run, "
        "or load a run whose records are already transformed."
    )


def test_readiness_issues_are_reported_across_pages(client: TestClient) -> None:
    rows = tuple(
        patient_row(f"PAT-{index}", family_name="", date_of_birth="1980-00-00")
        for index in range(1, 111)
    )
    response = client.post(
        "/api/runs",
        data={"name": "Many readiness issues", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=patient_csv(*rows)),
    )
    assert response.status_code == 201
    run = response.json()
    assert run["status"] == "readiness-blocked"
    assert run["metrics"]["records_read"] == 110
    assert run["metrics"]["readiness_rejected"] == 110
    first = _pages(client, run["id"], limit=100)
    second = _pages(client, run["id"], limit=200)
    assert len(first) == 220
    assert [item["id"] for item in first] == [item["id"] for item in second]
    assert all(item["phase"] == "readiness" for item in first)
    assert len({item["record_key"] for item in first}) == 110
    assert [(item["check_id"], item["source_value"]) for item in first[:2]] == [
        ("RDY-FMT-01", "1980-00-00"),
        ("RDY-REQ-01", ""),
    ]
    assert {item["id"] for item in first[:100]}.isdisjoint(
        item["id"] for item in first[100:]
    )
    assert len(first[100:]) == 120


def test_failed_issue_insert_keeps_no_partial_readiness_run(
    client: TestClient, monkeypatch
) -> None:
    def fail(conn, issue) -> None:
        raise RuntimeError("issue insert failed")

    monkeypatch.setattr(repository, "insert_issue", fail)
    before = {run.id for run in repository.list_runs()}
    with pytest.raises(RuntimeError, match="issue insert failed"):
        create_run(
            "Rollback readiness",
            PATIENT_PROFILE.id,
            "rollback.csv",
            patient_csv(patient_row("PAT-9301", family_name="")),
        )
    assert {run.id for run in repository.list_runs()} == before
    listed = client.get("/api/runs").json()
    assert all(item["name"] != "Rollback readiness" for item in listed["items"])
    with repository.transaction() as conn:
        leftover = conn.execute(
            """
            SELECT run_id FROM application.source_records
            WHERE run_id NOT IN (SELECT id FROM application.runs)
            """
        ).fetchone()
    assert leftover is None


def test_existing_created_run_is_not_rechecked_or_rewritten(client: TestClient) -> None:
    legacy = next(item for item in RUNS if item.id == "run-1042")
    created = legacy.model_copy(
        update={
            "id": "run-stage7",
            "name": "Stage 7 upload",
            "status": RunStatus.CREATED,
            "created_at": "2026-12-01T12:00:00Z",
            "source_file_name": "legacy-before-readiness.csv",
            "metrics": MigrationMetrics(
                records_read=1,
                readiness_rejected=0,
                transformation_rejected=0,
                blocked_at_load=0,
                loaded=0,
            ),
            "verification_status": VerificationStatus.NOT_RUN,
            "verification": None,
            "verification_attempts": [],
            "error_message": None,
            "verification_error": None,
            "verification_available": True,
            "verification_mode": "independent",
        },
        deep=True,
    )
    contents = patient_csv(patient_row("PAT-7001", family_name=""))
    profile = find_profile(PATIENT_PROFILE.id)
    assert profile is not None
    ingested = ingest_csv(
        contents,
        field_names=profile.source_field_names,
        profile_id=profile.id,
        profile_version=profile.version,
        limits=IngestionLimits(max_file_size_bytes=1024 * 1024, max_rows=10),
    )
    with repository.transaction() as conn:
        repository.insert_run(conn, created)
        repository.insert_ingested_source(conn, created.id, ingested)

    fresh = client.post(
        "/api/runs",
        data={"name": "After stage 8", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(),
    )
    assert fresh.status_code == 201
    assert fresh.json()["status"] == "ready-to-migrate"
    again = repository.get_run("run-stage7")
    assert again == created
    assert repository.list_readiness_eligibility("run-stage7") == ((1, None),)
    assert repository.list_issues("run-stage7") == []
    stored = repository.get_ingested_source("run-stage7")
    assert stored is not None
    assert stored.records[0].field("patient_ref") == "PAT-7001"
    assert stored.records[0].field("family_name") == ""
    blocked = client.post("/api/runs/run-stage7/migrate")
    assert blocked.status_code == 409
    assert repository.get_run("run-stage7") == created


def test_ingested_records_cannot_use_canned_verification(client: TestClient) -> None:
    source = next(item for item in RUNS if item.id == "run-1042")
    migrated = source.model_copy(
        update={
            "id": "run-pipeline",
            "name": "Ingested but marked migrated",
            "status": RunStatus.MIGRATED,
            "metrics": MigrationMetrics(
                records_read=1,
                readiness_rejected=0,
                transformation_rejected=0,
                blocked_at_load=0,
                loaded=1,
            ),
            "verification_status": VerificationStatus.NOT_RUN,
            "verification": None,
            "verification_attempts": [],
            "verification_error": None,
        },
        deep=True,
    )
    profile = find_profile(PATIENT_PROFILE.id)
    assert profile is not None
    ingested = ingest_csv(
        patient_csv(),
        field_names=profile.source_field_names,
        profile_id=profile.id,
        profile_version=profile.version,
        limits=IngestionLimits(max_file_size_bytes=1024 * 1024, max_rows=10),
    )
    with repository.transaction() as conn:
        repository.insert_run(conn, migrated)
        repository.insert_ingested_source(
            conn, migrated.id, ingested, eligibility={1: True}
        )
    refused = client.post("/api/runs/run-pipeline/verify")
    assert refused.status_code == 200
    body = refused.json()
    assert body["verification_status"] == "verification-failed"
    assert body["verification"] is None
    assert body["verification_mode"] == "independent"
    assert "no expectation snapshot" in body["verification_error"]
    again = repository.get_run("run-pipeline")
    assert again is not None
    assert again.verification_status is VerificationStatus.VERIFICATION_FAILED
    assert len(again.verification_attempts) == 1
    assert again.metrics.loaded == 1
    assert again.verification is None


def test_the_same_file_produces_the_same_readiness_issues(client: TestClient) -> None:
    body = patient_csv(
        patient_row("PAT-9403"),
        patient_row("PAT-9402", family_name=""),
        patient_row("PAT-9401", date_of_birth="1980-00-00"),
    )
    first = client.post(
        "/api/runs",
        data={"name": "Deterministic A", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=body),
    ).json()
    second = client.post(
        "/api/runs",
        data={"name": "Deterministic B", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=body),
    ).json()
    assert first["metrics"] == second["metrics"]
    assert first["metrics"]["records_read"] == 3
    assert first["metrics"]["readiness_rejected"] == 2
    assert first["status"] == second["status"] == "ready-to-migrate"
    left = client.get(f"/api/runs/{first['id']}/issues").json()["items"]
    right = client.get(f"/api/runs/{second['id']}/issues").json()["items"]
    def comparable(items: list[dict]) -> list[dict]:
        return [
            {
                "check_id": item["check_id"],
                "field": item["field"],
                "source_value": item["source_value"],
                "record_key": item["record_key"],
                "explanation": item["explanation"],
                "severity": item["severity"],
            }
            for item in items
        ]
    assert comparable(left) == comparable(right)
    assert left[0]["id"] != right[0]["id"]
