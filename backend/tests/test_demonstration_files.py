"""Sample CSV files and the outcomes specified independently of the pipeline."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.fixtures import PATIENT_PROFILE
from app.repository import repository

DEMONSTRATIONS = (
    Path(__file__).resolve().parents[2] / "frontend" / "public" / "demonstrations"
)

# Handwritten expectations. These literals are the specification in
# docs/demonstrations.md. They are not produced by the transformer.
SUCCESSFUL_DESTINATION = (
    {
        "patient_ref": "PAT-8101",
        "family_name": "Ng",
        "given_name": "Mina",
        "middle_name": None,
        "date_of_birth": "1988-04-12",
        "administrative_sex": "F",
        "postal_code": "SYN-201",
        "city": "Example City",
        "phone_number": "000-000-8101",
    },
    {
        "patient_ref": "PAT-8102",
        "family_name": "Okoye",
        "given_name": "Sam",
        "middle_name": "Lee",
        "date_of_birth": "1979-11-03",
        "administrative_sex": "M",
        "postal_code": "SYN-202",
        "city": "Example City",
        "phone_number": "000-000-8102",
    },
)

READINESS_ISSUES = (
    ("PAT-8201", "RDY-REQ-01", "family_name", ""),
    ("PAT-8202", "RDY-FMT-01", "date_of_birth", "1990-02-31"),
    ("PAT 8203", "RDY-KEY-01", "patient_ref", "PAT 8203"),
    ("PAT-8204", "RDY-DUP-01", "patient_ref", "PAT-8204"),
    ("PAT-8204", "RDY-DUP-01", "patient_ref", "PAT-8204"),
)

TRANSFORMATION_ISSUES = (
    ("PAT-8301", "TRN-MAP-01", "administrative_sex", "X"),
    ("PAT-8302", "OUT-LEN-01", "given_name", "A" * 41),
)

LOADED_AFTER_TRANSFORMATION_REJECTION = {
    "patient_ref": "PAT-8303",
    "family_name": "Shah",
    "given_name": "Priya",
    "middle_name": None,
    "date_of_birth": "1975-12-01",
    "administrative_sex": "U",
    "postal_code": "SYN-403",
    "city": "Example City",
    "phone_number": "000-000-8303",
}


def _upload(client: TestClient, name: str, filename: str) -> dict:
    payload = (DEMONSTRATIONS / filename).read_bytes()
    response = client.post(
        "/api/runs",
        data={"name": name, "profile_id": PATIENT_PROFILE.id},
        files={"source": (filename, payload, "text/csv")},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _issues(client: TestClient, run_id: str) -> list[tuple[str, str, str, str]]:
    response = client.get(f"/api/runs/{run_id}/issues", params={"limit": 200})
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == len(body["items"])
    return [
        (item["record_key"], item["check_id"], item["field"], item["source_value"])
        for item in body["items"]
    ]


def _destination(run_id: str) -> list[dict]:
    with repository.transaction() as conn:
        rows = conn.execute(
            """
            SELECT patient_ref, family_name, given_name, middle_name,
                   to_char(date_of_birth, 'YYYY-MM-DD') AS date_of_birth,
                   administrative_sex, postal_code, city, phone_number
            FROM target.patients
            WHERE migration_run_id = %s
            ORDER BY patient_ref
            """,
            (run_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def test_successful_migration_file_loads_the_specified_rows(client: TestClient):
    created = _upload(client, "Successful migration sample", "successful-migration.csv")
    assert created["status"] == "ready-to-migrate"
    assert created["verification_mode"] == "independent"
    assert created["metrics"]["records_read"] == 2
    assert created["metrics"]["readiness_rejected"] == 0
    assert _issues(client, created["id"]) == []

    migrated = client.post(f"/api/runs/{created['id']}/migrate")
    assert migrated.status_code == 200
    body = migrated.json()
    assert body["status"] == "migrated"
    assert body["metrics"]["records_read"] == 2
    assert body["metrics"]["readiness_rejected"] == 0
    assert body["metrics"]["transformation_rejected"] == 0
    assert body["metrics"]["blocked_at_load"] == 0
    assert body["metrics"]["loaded"] == 2
    assert _destination(created["id"]) == list(SUCCESSFUL_DESTINATION)

    verified = client.post(f"/api/runs/{created['id']}/verify")
    assert verified.status_code == 200
    outcome = verified.json()
    assert outcome["verification_status"] == "passed"
    assert outcome["verification"]["expected_records"] == 2
    assert outcome["verification"]["target_records_found"] == 2
    assert outcome["verification"]["matching"] == 2
    assert outcome["verification"]["missing"] == 0
    assert outcome["verification"]["unexpected"] == 0
    assert outcome["verification"]["changed"] == 0


def test_readiness_rejection_file_rejects_every_specified_record(client: TestClient):
    created = _upload(client, "Readiness rejection sample", "readiness-rejection.csv")
    assert created["status"] == "readiness-blocked"
    assert created["verification_mode"] == "independent"
    assert created["metrics"]["records_read"] == 5
    assert created["metrics"]["readiness_rejected"] == 5
    assert created["metrics"]["transformation_rejected"] == 0
    assert created["metrics"]["blocked_at_load"] == 0
    assert created["metrics"]["loaded"] == 0
    assert sorted(_issues(client, created["id"])) == sorted(READINESS_ISSUES)

    refused = client.post(f"/api/runs/{created['id']}/migrate")
    assert refused.status_code == 409
    assert _destination(created["id"]) == []


def test_transformation_rejection_file_loads_only_the_specified_row(
    client: TestClient,
):
    created = _upload(
        client,
        "Transformation rejection sample",
        "transformation-rejection.csv",
    )
    assert created["status"] == "ready-to-migrate"
    assert created["metrics"]["records_read"] == 3
    assert created["metrics"]["readiness_rejected"] == 0

    migrated = client.post(f"/api/runs/{created['id']}/migrate")
    assert migrated.status_code == 200
    body = migrated.json()
    assert body["status"] == "migrated"
    assert body["verification_mode"] == "independent"
    assert body["metrics"]["records_read"] == 3
    assert body["metrics"]["readiness_rejected"] == 0
    assert body["metrics"]["transformation_rejected"] == 2
    assert body["metrics"]["blocked_at_load"] == 0
    assert body["metrics"]["loaded"] == 1
    assert sorted(_issues(client, created["id"])) == sorted(TRANSFORMATION_ISSUES)
    assert _destination(created["id"]) == [LOADED_AFTER_TRANSFORMATION_REJECTION]

    verified = client.post(f"/api/runs/{created['id']}/verify")
    assert verified.status_code == 200
    outcome = verified.json()
    assert outcome["verification_status"] == "passed"
    assert outcome["verification"]["expected_records"] == 1
    assert outcome["verification"]["matching"] == 1
    assert outcome["verification"]["missing"] == 0
    assert outcome["verification"]["unexpected"] == 0
    assert outcome["verification"]["changed"] == 0


def test_mixed_sample_preserves_all_twenty_exclusions(client: TestClient):
    run = _upload(client, "Mixed patient intake", "patients-1000-mixed.csv")
    assert run["metrics"]["readiness_rejected"] == 10
    path = f"/api/runs/{run['id']}"
    assert client.post(path + "/migrate").status_code == 200
    response = client.post(path + "/verify")
    assert response.status_code == 200
    verified = response.json()
    assert verified["metrics"] == {
        "records_read": 1000,
        "readiness_rejected": 10,
        "transformation_rejected": 10,
        "blocked_at_load": 0,
        "loaded": 980,
    }
    assert verified["verification_status"] == "passed"
    assert verified["verification"]["matching"] == 980
    expected = [
        (f"SYN-{offset + index:05d}", rule, field, value)
        for offset in range(0, 1000, 200)
        for index, rule, field, value in (
            (1, "RDY-REQ-01", "family_name", ""),
            (2, "RDY-FMT-01", "date_of_birth", "1990-02-31"),
            (3, "TRN-MAP-01", "administrative_sex", "X"),
            (4, "OUT-LEN-01", "given_name", "A" * 41),
        )
    ]
    assert sorted(_issues(client, run["id"])) == expected


def test_full_size_sample_loads_and_matches(client: TestClient):
    run = _upload(client, "Full patient intake", "patients-10000-valid.csv")
    path = f"/api/runs/{run['id']}"
    assert client.post(path + "/migrate").status_code == 200
    response = client.post(path + "/verify")
    assert response.status_code == 200
    verified = response.json()
    assert verified["metrics"]["records_read"] == 10_000
    assert verified["metrics"]["loaded"] == 10_000
    assert verified["verification_status"] == "passed"
    assert verified["verification"]["matching"] == 10_000
