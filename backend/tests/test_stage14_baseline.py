"""Independent synthetic scenarios for the Stage 14 baseline.

Expected rows and issue identities are written here and in
baseline/fixtures. They are not produced by the transformer.
"""

import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from baseline.adapt_synthea_patients import adapt  # noqa: E402
from baseline.specify import expected_loaded_row, render_csv, scale_rows  # noqa: E402
from app.fixtures import PATIENT_PROFILE  # noqa: E402
from app.repository import repository  # noqa: E402

FIXTURES = ROOT / "baseline" / "fixtures"

# Hand-specified destination rows for baseline/fixtures/ward-rehearsal.csv.
WARD_DESTINATION = (
    {
        "patient_ref": "SYN-14001",
        "family_name": "Ng",
        "given_name": "Mina",
        "middle_name": None,
        "date_of_birth": "1988-04-12",
        "administrative_sex": "F",
        "postal_code": "SYN-201",
        "city": "Example City",
        "phone_number": "000-000-1401",
    },
    {
        "patient_ref": "SYN-14002",
        "family_name": "Okoye",
        "given_name": "Sam",
        "middle_name": "Lee",
        "date_of_birth": "1979-11-03",
        "administrative_sex": "M",
        "postal_code": "SYN-202",
        "city": "Example City",
        "phone_number": "000-000-1402",
    },
    {
        "patient_ref": "SYN-14003",
        "family_name": "Shah",
        "given_name": "Priya",
        "middle_name": None,
        "date_of_birth": "1975-12-01",
        "administrative_sex": "U",
        "postal_code": "SYN-403",
        "city": "Example City",
        "phone_number": "000-000-1403",
    },
    {
        "patient_ref": "SYN-14011",
        "family_name": "Ibarra",
        "given_name": "Nora",
        "middle_name": None,
        "date_of_birth": "1968-02-02",
        "administrative_sex": "F",
        "postal_code": "SYN-411",
        "city": "Example City",
        "phone_number": "000-000-1411",
    },
    {
        "patient_ref": "SYN-14012",
        "family_name": "Adeyemi",
        "given_name": "Eli",
        "middle_name": None,
        "date_of_birth": "2001-10-10",
        "administrative_sex": "U",
        "postal_code": "SYN-412",
        "city": "Example City",
        "phone_number": None,
    },
)

WARD_ISSUES = (
    ("SYN-14004", "RDY-REQ-01", "family_name", ""),
    ("SYN-14005", "RDY-FMT-01", "date_of_birth", "1990-02-31"),
    ("SYN 14006", "RDY-KEY-01", "patient_ref", "SYN 14006"),
    ("SYN-14007", "RDY-DUP-01", "patient_ref", "SYN-14007"),
    ("SYN-14007", "RDY-DUP-01", "patient_ref", "SYN-14007"),
    ("SYN-14009", "TRN-MAP-01", "administrative_sex", "X"),
    ("SYN-14010", "OUT-LEN-01", "given_name", "A" * 41),
)

# Hand-specified result of adapting the committed Synthea-shaped file.
ADAPTED_SYNTHEA = """patient_ref,family_name,given_name,middle_name,date_of_birth,administrative_sex,postal_code,city,phone_number
11111111-1111-4111-8111-111111111111,Ng,Mina,,1988-04-12,F,00001,Example City,
22222222-2222-4222-8222-222222222222,Okoye,Sam,,1979-11-03,M,00002,Example City,
33333333-3333-4333-8333-333333333333,Shah,,,1975-12-01,F,00003,Example City,
44444444-4444-4444-8444-444444444444,Shah,Priya,,1992-06-18,F,00004,Example City,
"""

SYNTHEA_DESTINATION = (
    {
        "patient_ref": "11111111-1111-4111-8111-111111111111",
        "family_name": "Ng",
        "given_name": "Mina",
        "middle_name": None,
        "date_of_birth": "1988-04-12",
        "administrative_sex": "F",
        "postal_code": "00001",
        "city": "Example City",
        "phone_number": None,
    },
    {
        "patient_ref": "22222222-2222-4222-8222-222222222222",
        "family_name": "Okoye",
        "given_name": "Sam",
        "middle_name": None,
        "date_of_birth": "1979-11-03",
        "administrative_sex": "M",
        "postal_code": "00002",
        "city": "Example City",
        "phone_number": None,
    },
    {
        "patient_ref": "44444444-4444-4444-8444-444444444444",
        "family_name": "Shah",
        "given_name": "Priya",
        "middle_name": None,
        "date_of_birth": "1992-06-18",
        "administrative_sex": "F",
        "postal_code": "00004",
        "city": "Example City",
        "phone_number": None,
    },
)


def _upload(client: TestClient, name: str, filename: str, payload: bytes) -> dict:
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


def _assert_invariant(metrics: dict) -> None:
    assert metrics["records_read"] == (
        metrics["readiness_rejected"]
        + metrics["transformation_rejected"]
        + metrics["blocked_at_load"]
        + metrics["loaded"]
    )


def test_ward_rehearsal_matches_the_hand_specified_outcome(client: TestClient):
    payload = (FIXTURES / "ward-rehearsal.csv").read_bytes()
    created = _upload(client, "Ward rehearsal", "ward-rehearsal.csv", payload)
    assert created["status"] == "ready-to-migrate"
    assert created["metrics"]["records_read"] == 12
    assert created["metrics"]["readiness_rejected"] == 5
    assert created["metrics"]["loaded"] == 0

    migrated = client.post(f"/api/runs/{created['id']}/migrate")
    assert migrated.status_code == 200
    body = migrated.json()
    assert body["status"] == "migrated"
    assert body["metrics"]["transformation_rejected"] == 2
    assert body["metrics"]["blocked_at_load"] == 0
    assert body["metrics"]["loaded"] == 5
    _assert_invariant(body["metrics"])
    assert sorted(_issues(client, created["id"])) == sorted(WARD_ISSUES)
    assert _destination(created["id"]) == list(WARD_DESTINATION)

    verified = client.post(f"/api/runs/{created['id']}/verify")
    assert verified.status_code == 200
    outcome = verified.json()
    assert outcome["verification_status"] == "passed"
    assert outcome["verification"]["expected_records"] == 5
    assert outcome["verification"]["target_records_found"] == 5
    assert outcome["verification"]["matching"] == 5
    assert outcome["verification"]["missing"] == 0
    assert outcome["verification"]["unexpected"] == 0
    assert outcome["verification"]["changed"] == 0


def test_synthea_shaped_file_is_rejected_until_adapted(client: TestClient):
    """The fixture is handcrafted with Synthea column names, not a Synthea export."""
    original_path = FIXTURES / "synthea-shaped-patients.csv"
    original = original_path.read_bytes()
    refused = client.post(
        "/api/runs",
        data={"name": "Raw Synthea shape", "profile_id": PATIENT_PROFILE.id},
        files={"source": ("synthea-shaped-patients.csv", original, "text/csv")},
    )
    assert refused.status_code == 422
    assert refused.json()["detail"] == (
        "The source file is missing header columns: patient_ref, family_name, "
        "given_name, middle_name, date_of_birth, administrative_sex, "
        "postal_code, city, phone_number."
    )
    assert original_path.read_bytes() == original

    adapted = adapt(original.decode("utf-8"))
    assert adapted == ADAPTED_SYNTHEA
    assert "not-a-real-ssn" not in adapted
    assert "Sample Street" not in adapted

    created = _upload(
        client,
        "Adapted Synthea shape",
        "adapted-synthea.csv",
        adapted.encode("utf-8"),
    )
    assert created["status"] == "ready-to-migrate"
    assert created["metrics"]["records_read"] == 4
    assert created["metrics"]["readiness_rejected"] == 1
    migrated = client.post(f"/api/runs/{created['id']}/migrate")
    assert migrated.status_code == 200
    body = migrated.json()
    assert body["metrics"]["loaded"] == 3
    assert body["metrics"]["transformation_rejected"] == 0
    assert body["metrics"]["blocked_at_load"] == 0
    _assert_invariant(body["metrics"])
    assert _issues(client, created["id"]) == [
        ("33333333-3333-4333-8333-333333333333", "RDY-REQ-01", "given_name", "")
    ]
    assert _destination(created["id"]) == list(SYNTHEA_DESTINATION)
    verified = client.post(f"/api/runs/{created['id']}/verify")
    assert verified.status_code == 200
    outcome = verified.json()
    assert outcome["verification_status"] == "passed"
    assert outcome["verification"]["matching"] == 3


def test_one_hundred_row_scale_matches_the_independent_expectation(client: TestClient):
    rows = scale_rows(100)
    expected = [expected_loaded_row(row) for row in rows]
    created = _upload(client, "Scale 100", "scale-100.csv", render_csv(rows))
    assert created["metrics"]["records_read"] == 100
    assert created["metrics"]["readiness_rejected"] == 0
    migrated = client.post(f"/api/runs/{created['id']}/migrate")
    assert migrated.status_code == 200
    body = migrated.json()
    assert body["metrics"]["loaded"] == 100
    assert body["metrics"]["transformation_rejected"] == 0
    assert body["metrics"]["blocked_at_load"] == 0
    _assert_invariant(body["metrics"])
    assert _destination(created["id"]) == expected
    verified = client.post(f"/api/runs/{created['id']}/verify")
    outcome = verified.json()
    assert outcome["verification_status"] == "passed"
    assert outcome["verification"]["matching"] == 100
