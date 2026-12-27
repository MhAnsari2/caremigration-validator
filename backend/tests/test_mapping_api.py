"""Mapped CSVs run through readiness, transformation, loading, and verification."""

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.fixtures import PATIENT_PROFILE, RUNS
from app.repository import repository
from samples import csv_upload, patient_csv

ROOT = Path(__file__).resolve().parents[2]
SYNTHEA = ROOT / "baseline" / "fixtures" / "synthea-shaped-patients.csv"
CLINIC = Path(__file__).resolve().parent / "fixtures" / "clinic-roster.csv"

SYNTHEA_HEADERS = (
    "Id",
    "BIRTHDATE",
    "DEATHDATE",
    "SSN",
    "PREFIX",
    "FIRST",
    "LAST",
    "SUFFIX",
    "MAIDEN",
    "MARITAL",
    "RACE",
    "ETHNICITY",
    "GENDER",
    "ADDRESS",
    "CITY",
    "STATE",
    "COUNTY",
    "ZIP",
)
SYNTHEA_IGNORED = (
    "DEATHDATE",
    "SSN",
    "PREFIX",
    "SUFFIX",
    "MAIDEN",
    "MARITAL",
    "RACE",
    "ETHNICITY",
    "ADDRESS",
    "STATE",
    "COUNTY",
)


def _field(
    name: str,
    source: str | None,
    *,
    absent: bool = False,
    date_format: str | None = None,
    codes_reviewed: bool = False,
    code_values: list[dict[str, str]] | None = None,
) -> dict:
    return {
        "destination_field": name,
        "source_column": source,
        "absent": absent,
        "date_format": date_format,
        "codes_reviewed": codes_reviewed,
        "code_values": code_values or [],
    }


def _document(fields: list[dict], ignored: list[str]) -> dict:
    return {
        "profile_id": PATIENT_PROFILE.id,
        "profile_version": PATIENT_PROFILE.version,
        "fields": fields,
        "ignored_columns": ignored,
    }


def synthea_mapping() -> dict:
    return _document(
        [
            _field("patient_ref", "Id"),
            _field("family_name", "LAST"),
            _field("given_name", "FIRST"),
            _field("middle_name", None, absent=True),
            _field("date_of_birth", "BIRTHDATE", date_format="YYYY-MM-DD"),
            _field(
                "administrative_sex",
                "GENDER",
                codes_reviewed=True,
                code_values=[
                    {"source_value": "M", "destination_value": "M"},
                    {"source_value": "F", "destination_value": "F"},
                ],
            ),
            _field("postal_code", "ZIP"),
            _field("city", "CITY"),
            _field("phone_number", None, absent=True),
        ],
        list(SYNTHEA_IGNORED),
    )


def clinic_mapping() -> dict:
    return _document(
        [
            _field("patient_ref", "MRN"),
            _field("family_name", "Last Name"),
            _field("given_name", "First Name"),
            _field("middle_name", None, absent=True),
            _field("date_of_birth", "DOB", date_format="MM/DD/YYYY"),
            _field(
                "administrative_sex",
                "Sex",
                codes_reviewed=True,
                code_values=[
                    {"source_value": "Female", "destination_value": "F"},
                    {"source_value": "Male", "destination_value": "M"},
                ],
            ),
            _field("postal_code", "Postal"),
            _field("city", "City Name"),
            _field("phone_number", None, absent=True),
        ],
        ["Notes"],
    )


def _post_mapped(client: TestClient, name: str, body: bytes, mapping: dict, filename: str):
    return client.post(
        "/api/runs",
        data={
            "name": name,
            "profile_id": PATIENT_PROFILE.id,
            "column_mapping": json.dumps(mapping),
        },
        files=csv_upload(name=filename, body=body),
    )


def _issues(client: TestClient, run_id: str) -> list[dict]:
    response = client.get(f"/api/runs/{run_id}/issues", params={"limit": 200})
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == len(body["items"])
    return body["items"]


def _patients(run_id: str) -> list[dict]:
    with repository.transaction() as conn:
        rows = conn.execute(
            """
            SELECT patient_ref, family_name, given_name, middle_name,
                   date_of_birth::text AS date_of_birth, administrative_sex,
                   postal_code, city, phone_number
            FROM target.patients
            WHERE migration_run_id = %s
            ORDER BY patient_ref
            """,
            (run_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def _provenance(run_id: str) -> tuple[dict, list[dict]]:
    with repository.transaction() as conn:
        batch = conn.execute(
            """
            SELECT headers, original_headers, column_mapping
            FROM application.source_batches
            WHERE run_id = %s
            """,
            (run_id,),
        ).fetchone()
        rows = conn.execute(
            """
            SELECT record_number, source_line, fields
            FROM application.source_records
            WHERE run_id = %s
            ORDER BY record_number
            """,
            (run_id,),
        ).fetchall()
    return dict(batch), [dict(row) for row in rows]


def _run_count(client: TestClient) -> int:
    response = client.get("/api/runs", params={"limit": 1})
    assert response.status_code == 200
    return response.json()["total"]


def test_suggestions_are_not_applied_and_a_missing_mapping_stores_nothing(
    client: TestClient,
) -> None:
    before = _run_count(client)
    review = client.post(
        "/api/mapping-review",
        data={"profile_id": PATIENT_PROFILE.id},
        files=csv_upload(name="synthea-shaped-patients.csv", body=SYNTHEA.read_bytes()),
    )
    assert review.status_code == 200
    body = review.json()
    assert body["validation"]["accepted"] is False
    suggested = {
        item["destination_field"]: item["source_column"] for item in body["suggestions"]
    }
    assert suggested["family_name"] == "LAST"
    assert suggested["patient_ref"] == "Id"
    assert "SSN" not in suggested.values()
    created = client.post(
        "/api/runs",
        data={"name": "Unmapped synthea", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(name="synthea-shaped-patients.csv", body=SYNTHEA.read_bytes()),
    )
    assert created.status_code == 422
    assert _run_count(client) == before
    kept = client.get("/api/runs/run-1043")
    assert kept.status_code == 200
    assert kept.json()["id"] == "run-1043"


def test_missing_required_mapping_is_rejected_before_a_run_is_stored(
    client: TestClient,
) -> None:
    before = _run_count(client)
    mapping = synthea_mapping()
    for field in mapping["fields"]:
        if field["destination_field"] == "given_name":
            field["source_column"] = None
    response = _post_mapped(
        client, "Missing given name", SYNTHEA.read_bytes(), mapping, "synthea.csv"
    )
    assert response.status_code == 422
    assert "given_name" in response.json()["detail"]
    assert _run_count(client) == before


def test_synthea_shaped_csv_migrates_without_an_external_conversion(
    client: TestClient,
) -> None:
    response = _post_mapped(
        client,
        "Synthea shaped",
        SYNTHEA.read_bytes(),
        synthea_mapping(),
        "synthea-shaped-patients.csv",
    )
    assert response.status_code == 201
    run = response.json()
    assert run["metrics"]["records_read"] == 4
    assert run["metrics"]["readiness_rejected"] == 1
    issues = _issues(client, run["id"])
    assert len(issues) == 1
    assert issues[0]["check_id"] == "RDY-REQ-01"
    assert issues[0]["field"] == "given_name"
    assert issues[0]["source_value"] == ""
    assert "FIRST" in issues[0]["explanation"]
    assert "raw value is empty" in issues[0]["explanation"]
    migrated = client.post(f"/api/runs/{run['id']}/migrate")
    assert migrated.status_code == 200
    metrics = migrated.json()["metrics"]
    assert metrics["records_read"] == 4
    assert metrics["readiness_rejected"] == 1
    assert metrics["transformation_rejected"] == 0
    assert metrics["blocked_at_load"] == 0
    assert metrics["loaded"] == 3
    verified = client.post(f"/api/runs/{run['id']}/verify")
    assert verified.status_code == 200
    verification = verified.json()["verification"]
    assert verified.json()["verification_status"] == "passed"
    assert verification["matching"] == 3
    assert verification["missing"] == 0
    assert verification["unexpected"] == 0
    rows = _patients(run["id"])
    assert [row["patient_ref"] for row in rows] == [
        "11111111-1111-4111-8111-111111111111",
        "22222222-2222-4222-8222-222222222222",
        "44444444-4444-4444-8444-444444444444",
    ]
    assert rows[0]["given_name"] == "Mina"
    assert rows[0]["family_name"] == "Ng"
    assert rows[0]["date_of_birth"] == "1988-04-12"
    assert rows[0]["administrative_sex"] == "F"
    assert rows[0]["middle_name"] is None
    assert rows[0]["phone_number"] is None
    assert all(row["city"] == "Example City" for row in rows)
    batch, records = _provenance(run["id"])
    assert batch["headers"] == list(SYNTHEA_HEADERS)
    assert batch["original_headers"] == list(SYNTHEA_HEADERS)
    assert batch["column_mapping"]["ignored_columns"] == list(SYNTHEA_IGNORED)
    sex = next(
        field
        for field in batch["column_mapping"]["fields"]
        if field["destination_field"] == "administrative_sex"
    )
    assert sex["codes_reviewed"] is True
    assert {item["source_value"] for item in sex["code_values"]} == {"F", "M"}
    first = records[2]
    assert first["record_number"] == 3
    assert first["source_line"] == 4
    stored = {item["name"]: item["value"] for item in first["fields"]}
    assert stored["SSN"] == "not-a-real-ssn"
    assert stored["FIRST"] == ""
    assert stored["BIRTHDATE"] == "1975-12-01"
    assert "given_name" not in stored


def test_differently_structured_csv_migrates_and_keeps_absence_separate(
    client: TestClient,
) -> None:
    response = _post_mapped(
        client,
        "Clinic roster",
        CLINIC.read_bytes(),
        clinic_mapping(),
        "clinic-roster.csv",
    )
    assert response.status_code == 201
    run = response.json()
    assert run["metrics"] == {
        "records_read": 2,
        "readiness_rejected": 0,
        "transformation_rejected": 0,
        "blocked_at_load": 0,
        "loaded": 0,
    }
    migrated = client.post(f"/api/runs/{run['id']}/migrate")
    assert migrated.status_code == 200
    metrics = migrated.json()["metrics"]
    assert metrics["loaded"] == 2
    assert (
        metrics["records_read"]
        == metrics["readiness_rejected"]
        + metrics["transformation_rejected"]
        + metrics["blocked_at_load"]
        + metrics["loaded"]
    )
    verified = client.post(f"/api/runs/{run['id']}/verify")
    assert verified.json()["verification_status"] == "passed"
    assert verified.json()["verification"]["matching"] == 2
    rows = {row["patient_ref"]: row for row in _patients(run["id"])}
    assert rows["CL-100"]["date_of_birth"] == "1988-04-12"
    assert rows["CL-100"]["administrative_sex"] == "F"
    assert rows["CL-100"]["postal_code"] == "00001"
    assert rows["CL-100"]["middle_name"] is None
    assert rows["CL-100"]["phone_number"] is None
    assert rows["CL-101"]["postal_code"] is None
    assert rows["CL-101"]["date_of_birth"] == "1979-11-03"
    batch, records = _provenance(run["id"])
    phone = next(
        field
        for field in batch["column_mapping"]["fields"]
        if field["destination_field"] == "phone_number"
    )
    postal = next(
        field
        for field in batch["column_mapping"]["fields"]
        if field["destination_field"] == "postal_code"
    )
    assert phone["absent"] is True
    assert phone["source_column"] is None
    assert postal["absent"] is False
    assert postal["source_column"] == "Postal"
    second = {item["name"]: item["value"] for item in records[1]["fields"]}
    assert second["Postal"] == ""
    assert second["DOB"] == "11/03/1979"
    assert second["Notes"] == "second row"
    assert "phone_number" not in second
    assert records[0]["source_line"] == 2


def test_invalid_dates_unmapped_codes_and_duplicate_keys_keep_the_count_invariant(
    client: TestClient,
) -> None:
    body = (
        "MRN,Last Name,First Name,DOB,Sex,City Name,Postal,Notes\n"
        "CL-200,Ng,Mina,04/12/1988,Female,Example City,00001,good\n"
        "CL-201,Shah,,12/01/1975,Female,Example City,00002,missing given\n"
        "CL-202,Adeyemi,Tari,02/31/1992,Female,Example City,00003,bad date\n"
        "CL-203,Okoye,Sam,06/18/1992,X,Example City,00004,bad sex\n"
        "CL-204,Ibrahim,Noor,01/02/1980,Female,Example City,00005,kept\n"
        "CL-200,Ng,Mina,04/12/1988,Male,Example City,00006,duplicate\n"
    ).encode()
    response = _post_mapped(client, "Mixed mapping", body, clinic_mapping(), "mixed.csv")
    assert response.status_code == 201
    run = response.json()
    assert run["metrics"]["records_read"] == 6
    assert run["metrics"]["readiness_rejected"] == 4
    migrated = client.post(f"/api/runs/{run['id']}/migrate")
    metrics = migrated.json()["metrics"]
    assert metrics["transformation_rejected"] == 1
    assert metrics["blocked_at_load"] == 0
    assert metrics["loaded"] == 1
    assert metrics["records_read"] == 6
    issues = _issues(client, run["id"])
    by_check = {}
    for issue in issues:
        by_check.setdefault(issue["check_id"], []).append(issue)
    assert len(by_check["RDY-DUP-01"]) == 2
    assert "MRN" in by_check["RDY-DUP-01"][0]["explanation"]
    empty = by_check["RDY-REQ-01"][0]
    assert empty["source_value"] == ""
    assert "First Name" in empty["explanation"]
    assert "raw value is empty" in empty["explanation"]
    invalid = by_check["RDY-FMT-01"][0]
    assert invalid["source_value"] == "02/31/1992"
    assert "MM/DD/YYYY" in invalid["explanation"]
    assert "was not rewritten" in invalid["explanation"]
    unmapped = by_check["TRN-MAP-01"][0]
    assert unmapped["source_value"] == "X"
    assert unmapped["check_name"] == "Administrative sex code is not mapped"
    assert "Sex" in unmapped["explanation"]
    verified = client.post(f"/api/runs/{run['id']}/verify")
    assert verified.json()["verification_status"] == "passed"
    assert verified.json()["verification"]["matching"] == 1
    assert [row["patient_ref"] for row in _patients(run["id"])] == ["CL-204"]


def test_strict_profile_ingest_still_has_no_stored_mapping(client: TestClient) -> None:
    response = client.post(
        "/api/runs",
        data={"name": "Strict profile", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=patient_csv()),
    )
    assert response.status_code == 201
    batch, _records = _provenance(response.json()["id"])
    assert batch["column_mapping"] is None
    assert batch["original_headers"] is None
    migrated = client.post(f"/api/runs/{response.json()['id']}/migrate")
    assert migrated.status_code == 200
    assert migrated.json()["metrics"]["loaded"] == 1


def test_a_mapped_file_wider_than_the_discovery_cap_is_rejected(client: TestClient) -> None:
    before = _run_count(client)
    headers = [f"C{index}" for index in range(201)]
    body = (",".join(headers) + "\n" + ",".join("x" for _ in headers) + "\n").encode()
    response = _post_mapped(client, "Too wide", body, clinic_mapping(), "wide.csv")
    assert response.status_code == 422
    assert "200" in response.json()["detail"]
    assert _run_count(client) == before
    assert len(RUNS) == 6
