from fastapi.testclient import TestClient

from app import fixtures
from app.fixtures import PATIENT_PROFILE
from app.repository import repository
from samples import csv_upload, patient_csv, patient_row


def test_meta_and_profile_describe_the_mvp_scope(client: TestClient) -> None:
    meta = client.get("/api/meta").json()
    assert meta == {
        "engine_version": "0.1.0",
        "max_file_size_mb": 5,
        "max_rows": 10000,
        "max_discovery_columns": 200,
    }

    profiles = client.get("/api/profiles").json()
    assert profiles["items"] == [profile.model_dump() for profile in fixtures.PROFILES]
    assert [item["id"] for item in profiles["items"]] == [
        "profile-patient-v1",
        "profile-facility-v1",
    ]
    assert profiles["items"][0] == PATIENT_PROFILE.model_dump()
    assert profiles["items"][0]["entity"] == "Patient"
    assert profiles["items"][0]["key_field"] == "patient_ref"

    missing = client.get("/api/profiles/does-not-exist")
    assert missing.status_code == 404


def test_list_runs_pages_with_limit_and_offset(client: TestClient) -> None:
    full = client.get("/api/runs")
    assert full.status_code == 200
    body = full.json()
    assert body["limit"] == 100
    assert body["offset"] == 0
    assert body["total"] == len(body["items"])
    assert body["total"] > 2

    first = client.get("/api/runs", params={"limit": 2, "offset": 0})
    second = client.get("/api/runs", params={"limit": 2, "offset": 2})
    assert first.status_code == 200
    assert second.status_code == 200
    first_body = first.json()
    second_body = second.json()
    assert first_body["total"] == body["total"]
    assert second_body["total"] == body["total"]
    assert first_body["limit"] == 2 and first_body["offset"] == 0
    assert second_body["limit"] == 2 and second_body["offset"] == 2
    assert [item["id"] for item in first_body["items"]] == [
        item["id"] for item in body["items"][:2]
    ]
    assert [item["id"] for item in second_body["items"]] == [
        item["id"] for item in body["items"][2:4]
    ]
    assert set(item["id"] for item in first_body["items"]).isdisjoint(
        item["id"] for item in second_body["items"]
    )

    too_large = client.get("/api/runs", params={"limit": 201})
    assert too_large.status_code == 422


def test_list_runs_returns_newest_fixtures_first(client: TestClient) -> None:
    response = client.get("/api/runs")
    assert response.status_code == 200
    body = response.json()
    ids = [run["id"] for run in body["items"]]
    assert body["total"] == len(ids)
    assert ids[0] == "run-1043"
    assert "run-1038" in ids
    assert "run-1039" in ids


def test_get_run_includes_loading_anomaly_and_verification(client: TestClient) -> None:
    response = client.get("/api/runs/run-1043")
    assert response.status_code == 200
    run = response.json()
    assert run["status"] == "migrated"
    assert run["metrics"]["blocked_at_load"] == 1
    assert run["verification_status"] == "issues-found"
    assert run["verification"]["matching"] == 412


def test_get_run_unknown_is_404(client: TestClient) -> None:
    response = client.get("/api/runs/run-missing")
    assert response.status_code == 404
    assert response.json()["detail"] == "Run 'run-missing' was not found."


def test_issues_include_loading_constraint_and_accept_filters(client: TestClient) -> None:
    all_issues = client.get("/api/runs/run-1043/issues")
    assert all_issues.status_code == 200
    payload = all_issues.json()
    assert payload["total"] == 9
    assert payload["items"][0]["phase"] == "readiness"
    loading = next(item for item in payload["items"] if item["phase"] == "loading")
    assert loading["database_constraint"] == "UNIQUE (patient_ref)"
    assert loading["attempted_value"] == "PAT-1021"

    filtered = client.get(
        "/api/runs/run-1043/issues",
        params={"phase": "loading", "severity": "high"},
    )
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["id"] == "iss-006"

    search = client.get("/api/runs/run-1043/issues", params={"search": "PAT-1027"})
    assert search.json()["total"] == 1
    assert search.json()["items"][0]["check_id"] == "VFY-CHG-01"


def test_issue_resolution_can_be_patched(client: TestClient) -> None:
    response = client.patch(
        "/api/issues/iss-002",
        json={"resolution": "accepted", "note": "Signed off for this rehearsal."},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["resolution"] == "accepted"
    assert body["note"] == "Signed off for this rehearsal."

    reread = client.get("/api/issues/iss-002")
    assert reread.json()["resolution"] == "accepted"

    empty = client.patch("/api/issues/iss-002", json={})
    assert empty.status_code == 422


def test_create_run_checks_readiness_and_keeps_source_values(
    client: TestClient,
) -> None:
    body = patient_csv(
        patient_row("PAT-9002", given_name="  Lin  "),
        patient_row("PAT-9001", administrative_sex="X", date_of_birth="1980-00-00"),
    )
    response = client.post(
        "/api/runs",
        data={"name": "  Cutover rehearsal 4  ", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=body),
    )
    assert response.status_code == 201
    run = response.json()
    assert run["name"] == "Cutover rehearsal 4"
    assert run["status"] == "ready-to-migrate"
    assert run["source_file_name"] == "legacy-patients.csv"
    assert run["profile_id"] == PATIENT_PROFILE.id
    assert run["profile_version"] == "v1"
    assert run["metrics"] == {
        "records_read": 2,
        "readiness_rejected": 1,
        "transformation_rejected": 0,
        "blocked_at_load": 0,
        "loaded": 0,
    }

    listed = client.get("/api/runs").json()
    assert listed["items"][0]["id"] == run["id"]
    issues = client.get(f"/api/runs/{run['id']}/issues").json()
    assert issues["total"] == 1
    issue = issues["items"][0]
    assert issue["check_id"] == "RDY-FMT-01"
    assert issue["field"] == "date_of_birth"
    assert issue["source_value"] == "1980-00-00"
    assert issue["record_key"] == "PAT-9001"
    assert issue["severity"] == "high"

    stored = repository.get_ingested_source(run["id"])
    assert stored is not None
    assert stored.profile_id == "profile-patient-v1"
    assert stored.profile_version == "v1"
    assert stored.records[0].field("given_name") == "  Lin  "
    assert stored.records[1].field("administrative_sex") == "X"
    assert stored.records[1].field("date_of_birth") == "1980-00-00"
    assert repository.list_readiness_eligibility(run["id"]) == ((1, True), (2, False))
    started = client.post(f"/api/runs/{run['id']}/migrate")
    assert started.status_code == 200
    migrated = started.json()
    assert migrated["status"] == "migrated"
    assert migrated["metrics"]["loaded"] == 1
    assert migrated["metrics"]["blocked_at_load"] == 0
    assert migrated["metrics"]["transformation_rejected"] == 0
    assert migrated["metrics"]["readiness_rejected"] == 1
    assert migrated["metrics"]["records_read"] == 2
    again = repository.get_ingested_source(run["id"])
    assert again is not None
    assert again.records[0].field("patient_ref") == "PAT-9002"
    assert again.records[0].field("given_name") == "  Lin  "
    assert again.records[1].field("administrative_sex") == "X"
    assert again.records[1].field("date_of_birth") == "1980-00-00"


def test_create_run_rejects_invalid_requests(client: TestClient) -> None:
    missing_name = client.post(
        "/api/runs",
        data={"name": "   ", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(),
    )
    assert missing_name.status_code == 422

    unknown_profile = client.post(
        "/api/runs",
        data={"name": "Bad profile", "profile_id": "profile-unknown"},
        files=csv_upload(),
    )
    assert unknown_profile.status_code == 422

    not_csv = client.post(
        "/api/runs",
        data={"name": "Not csv", "profile_id": PATIENT_PROFILE.id},
        files={"source": ("patients.txt", patient_csv(), "text/plain")},
    )
    assert not_csv.status_code == 422

    too_big = client.post(
        "/api/runs",
        data={"name": "Too big", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=b"x" * (5 * 1024 * 1024 + 1)),
    )
    assert too_big.status_code == 422
    assert too_big.json()["detail"] == "The source file exceeds the 5 MB upload limit."

    short = client.post(
        "/api/runs",
        data={"name": "Short row", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=patient_csv() + b"PAT-9002\n"),
    )
    assert short.status_code == 422
    assert short.json()["detail"] == (
        "Row 3 has 1 column but the header declares 9 columns."
    )
    assert client.get("/api/runs").json()["total"] == 6


def test_ingestion_limits_are_applied_to_the_upload(
    client: TestClient, monkeypatch
) -> None:
    monkeypatch.setattr(fixtures, "MAX_FILE_SIZE_BYTES", 20)
    oversized = client.post(
        "/api/runs",
        data={"name": "Tiny cap", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=b"x" * 21),
    )
    assert oversized.status_code == 422
    assert oversized.json()["detail"] == (
        "The source file exceeds the 20 byte upload limit."
    )

    monkeypatch.setattr(fixtures, "MAX_FILE_SIZE_BYTES", 5 * 1024 * 1024)
    monkeypatch.setattr(fixtures, "MAX_ROWS", 1)
    too_many = client.post(
        "/api/runs",
        data={"name": "Two rows", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(
            body=patient_csv(patient_row("PAT-9001"), patient_row("PAT-9002"))
        ),
    )
    assert too_many.status_code == 422
    assert too_many.json()["detail"] == "The source file exceeds the 1 row limit."
    assert client.get("/api/runs").json()["total"] == 6


def test_upload_read_stops_one_byte_past_the_cap(
    client: TestClient, monkeypatch
) -> None:
    from app import operations

    seen: dict[str, int] = {}
    real = operations.create_run

    def wrapped(
        name: str,
        profile_id: str,
        source_file_name: str,
        contents: bytes,
        column_mapping: str | None = None,
        configuration_revision_id: str | None = None,
        configuration_confirmed: bool = False,
    ):
        seen["nbytes"] = len(contents)
        return real(
            name,
            profile_id,
            source_file_name,
            contents,
            column_mapping,
            configuration_revision_id,
            configuration_confirmed,
        )

    monkeypatch.setattr(operations, "create_run", wrapped)
    valid = patient_csv()
    monkeypatch.setattr(fixtures, "MAX_FILE_SIZE_BYTES", len(valid))
    accepted = client.post(
        "/api/runs",
        data={"name": "Exact cap", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=valid),
    )
    assert accepted.status_code == 201
    assert seen["nbytes"] == len(valid)

    monkeypatch.setattr(fixtures, "MAX_FILE_SIZE_BYTES", 20)
    rejected = client.post(
        "/api/runs",
        data={"name": "Over cap", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=b"x" * 500),
    )
    assert seen["nbytes"] == 21
    assert rejected.status_code == 422
    assert rejected.json()["detail"] == (
        "The source file exceeds the 20 byte upload limit."
    )
    assert client.get("/api/runs").json()["total"] == 7


def test_null_character_does_not_create_a_run(client: TestClient) -> None:
    body = patient_csv(patient_row(family_name="North\x00gate"))
    response = client.post(
        "/api/runs",
        data={"name": "Null character", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=body),
    )
    assert response.status_code == 422
    assert response.json()["detail"] == (
        "The source file contains a null character, which cannot be stored."
    )
    assert client.get("/api/runs").json()["total"] == 6
    listed = client.get("/api/runs").json()
    assert all(item["name"] != "Null character" for item in listed["items"])


def test_migrate_and_verify_are_synchronous_state_transitions(client: TestClient) -> None:
    ready = client.get("/api/runs/run-1039").json()
    assert ready["status"] == "ready-to-migrate"

    migrated = client.post("/api/runs/run-1039/migrate")
    assert migrated.status_code == 200
    body = migrated.json()
    assert body["status"] == "migrated"
    assert body["metrics"]["loaded"] == 79
    assert body["metrics"]["records_read"] == (
        body["metrics"]["readiness_rejected"]
        + body["metrics"]["transformation_rejected"]
        + body["metrics"]["blocked_at_load"]
        + body["metrics"]["loaded"]
    )
    assert body["verification_status"] == "not-run"

    again = client.post("/api/runs/run-1039/migrate")
    assert again.status_code == 409

    verified = client.post("/api/runs/run-1039/verify")
    assert verified.status_code == 200
    result = verified.json()
    assert result["verification_status"] == "passed"
    assert result["verification"]["matching"] == 79
    assert len(result["verification_attempts"]) == 1


def test_verify_is_rejected_before_migration(client: TestClient) -> None:
    response = client.post("/api/runs/run-1039/verify")
    assert response.status_code == 409


def test_verify_rerun_keeps_fixture_findings(client: TestClient) -> None:
    response = client.post("/api/runs/run-1043/verify")
    assert response.status_code == 200
    body = response.json()
    assert body["verification_status"] == "issues-found"
    assert len(body["verification_attempts"]) == 2
    assert body["verification"]["matching"] == 412


def test_verification_failed_fixture_stays_failed(client: TestClient) -> None:
    response = client.get("/api/runs/run-1038")
    run = response.json()
    assert run["status"] == "migrated"
    assert run["verification_status"] == "verification-failed"
    assert run["verification"] is None
    assert run["verification_error"]

    rerun = client.post("/api/runs/run-1038/verify")
    assert rerun.json()["verification_status"] == "verification-failed"
    assert len(rerun.json()["verification_attempts"]) == 2


def test_failed_run_has_no_issues_or_counts(client: TestClient) -> None:
    run = client.get("/api/runs/run-1040").json()
    assert run["status"] == "failed"
    assert run["metrics"]["records_read"] == 0
    issues = client.get("/api/runs/run-1040/issues").json()
    assert issues["total"] == 0
