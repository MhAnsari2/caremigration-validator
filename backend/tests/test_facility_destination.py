"""Healthcare facility destination: contract, load, and independent verification."""

import json

from fastapi.testclient import TestClient

from app.destination import insert_for_run
from app.destination_contracts import FACILITIES
from app.fixtures import PATIENT_PROFILE
from app.profiles import find_profile, patient_profile
from app.repository import repository
from samples import csv_upload, patient_csv, patient_row
from test_mapping_api import clinic_mapping

FACILITY = find_profile("profile-facility-v1")
assert FACILITY is not None

FIELDS = FACILITY.source_field_names


def _row(
    facility_ref: str = "FAC-1",
    **overrides: str,
) -> tuple[str, ...]:
    values = {
        "facility_ref": facility_ref,
        "facility_name": "North Clinic",
        "facility_type": "clinic",
        "city": "Example City",
        "postal_code": "SYN-100",
        "phone_number": "000-000-0000",
        "licensed_on": "2012-04-01",
    }
    values.update(overrides)
    return tuple(values[name] for name in FIELDS)


def _csv(*rows: tuple[str, ...]) -> bytes:
    lines = [",".join(FIELDS)]
    for row in rows:
        lines.append(",".join(row))
    return ("\n".join(lines) + "\n").encode("utf-8")


def _create(client: TestClient, name: str, body: bytes, profile_id: str = FACILITY.id) -> dict:
    response = client.post(
        "/api/runs",
        data={"name": name, "profile_id": profile_id},
        files=csv_upload(name=f"{name}.csv", body=body),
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


def _issues(client: TestClient, run_id: str, phase: str) -> list[dict]:
    response = client.get(f"/api/runs/{run_id}/issues", params={"phase": phase})
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _pairs(**overrides: str | None) -> tuple[tuple[str, str | None], ...]:
    values = {
        "facility_ref": "FAC-OK",
        "facility_name": "North Clinic",
        "facility_type": "clinic",
        "city": "Example City",
        "postal_code": "SYN-100",
        "phone_number": "000-000-0000",
        "licensed_on": "2012-04-01",
    }
    values.update(overrides)
    return tuple((name, values[name]) for name in FACILITIES.field_names)


def test_profiles_publish_both_contracts(client: TestClient) -> None:
    response = client.get("/api/profiles")
    assert response.status_code == 200
    items = {item["id"]: item for item in response.json()["items"]}
    assert set(items) == {"profile-patient-v1", "profile-facility-v1"}
    facility = items["profile-facility-v1"]
    assert facility["version"] == "v1"
    assert facility["entity"] == "Healthcare facility"
    assert facility["key_field"] == "facility_ref"
    assert facility["output_contract"].startswith("target.facilities")
    fields = {field["name"]: field for field in facility["target_fields"]}
    assert fields["facility_ref"]["required"] is True
    assert fields["facility_ref"]["max_length"] == 64
    assert fields["facility_type"]["allowed_values"] == ["hospital", "clinic", "laboratory"]
    assert fields["city"]["required"] is False
    assert fields["licensed_on"] == {
        "name": "licensed_on",
        "type": "date",
        "required": True,
        "max_length": None,
        "allowed_values": None,
    }
    patient = items["profile-patient-v1"]
    assert patient["key_field"] == "patient_ref"
    assert [field["name"] for field in patient["target_fields"]] == list(
        patient_profile().source_field_names
    )


def test_facility_migration_verifies_and_keeps_the_count_invariant(client: TestClient) -> None:
    created = _create(
        client,
        "Facility rehearsal",
        _csv(_row("FAC-1"), _row("FAC-2", facility_name="Harbor Laboratory", facility_type="Laboratory")),
    )
    assert created["status"] == "ready-to-migrate"
    assert created["metrics"]["records_read"] == 2
    migrated = _migrate(client, created["id"])
    metrics = migrated["metrics"]
    assert metrics["records_read"] == (
        metrics["readiness_rejected"]
        + metrics["transformation_rejected"]
        + metrics["blocked_at_load"]
        + metrics["loaded"]
    )
    assert metrics["loaded"] == 2
    verified = _verify(client, created["id"])
    assert verified["verification_status"] == "passed"
    assert verified["verification"] == {
        "expected_records": 2,
        "target_records_found": 2,
        "matching": 2,
        "missing": 0,
        "unexpected": 0,
        "changed": 0,
    }
    assert verified["verification_mode"] == "independent"


def test_facility_readiness_rejects_required_fields_dates_and_duplicate_keys(
    client: TestClient,
) -> None:
    created = _create(
        client,
        "Facility readiness",
        _csv(
            _row("FAC-1"),
            _row("FAC-BLANK", facility_name=""),
            _row("FAC-DATE", licensed_on="2020-02-31"),
            _row("FAC-DUP"),
            _row("FAC-DUP", facility_name="Second copy"),
        ),
    )
    assert created["status"] == "ready-to-migrate"
    metrics = created["metrics"]
    assert metrics["records_read"] == 5
    assert metrics["readiness_rejected"] == 4
    fields = {item["record_key"]: item["field"] for item in _issues(client, created["id"], "readiness")}
    assert fields["FAC-BLANK"] == "facility_name"
    assert fields["FAC-DATE"] == "licensed_on"
    assert fields["FAC-DUP"] == "facility_ref"


def test_an_unsupported_facility_type_is_a_transformation_rejection(client: TestClient) -> None:
    created = _create(
        client,
        "Unsupported facility type",
        _csv(_row("FAC-1"), _row("FAC-BAD", facility_type="urgent-care")),
    )
    migrated = _migrate(client, created["id"])
    metrics = migrated["metrics"]
    assert metrics["records_read"] == 2
    assert metrics["readiness_rejected"] == 0
    assert metrics["transformation_rejected"] == 1
    assert metrics["blocked_at_load"] == 0
    assert metrics["loaded"] == 1
    issue = _issues(client, created["id"], "transformation")[0]
    assert issue["record_key"] == "FAC-BAD"
    assert issue["field"] == "facility_type"
    assert issue["source_value"] == "urgent-care"
    assert issue["check_id"] == "TRN-MAP-01"
    assert issue["check_name"] == "Facility type code is not mapped"
    verified = _verify(client, created["id"])
    assert verified["verification_status"] == "passed"
    assert verified["verification"]["matching"] == 1


def test_physical_facility_constraints_refuse_bad_rows(client: TestClient) -> None:
    created = _create(client, "Physical seed", _csv(_row("FAC-SEED")))
    with repository.transaction() as conn:
        insert_for_run(conn, "facilities", created["id"], _pairs(facility_ref="FAC-OK"))
        refused = []
        for label, values in (
            ("type", _pairs(facility_ref="FAC-TYPE", facility_type="ward")),
            ("length", _pairs(facility_ref="FAC-LONG", facility_name="A" * 121)),
            ("required", _pairs(facility_ref="FAC-NULL", facility_name=None)),
            ("date", _pairs(facility_ref="FAC-DATE", licensed_on="not-a-date")),
            ("duplicate", _pairs(facility_ref="FAC-OK", facility_name="Should Not Replace")),
        ):
            try:
                insert_for_run(conn, "facilities", created["id"], values)
            except Exception as error:
                refused.append((label, error))
            else:
                refused.append((label, None))
    by_label = dict(refused)
    assert by_label["type"].constraint == "facilities_facility_type_allowed"
    assert by_label["type"].field == "facility_type"
    assert by_label["type"].attempted_value == "ward"
    assert by_label["length"].constraint == "facilities_facility_name_length"
    assert by_label["length"].attempted_value == "A" * 121
    assert by_label["required"].constraint == "facilities_facility_name_required"
    assert by_label["required"].attempted_value == "null"
    assert by_label["date"].constraint == "date"
    assert by_label["date"].field == "licensed_on"
    assert by_label["duplicate"].constraint == "facilities_run_business_key"
    assert by_label["duplicate"].field == "facility_ref"


def test_facility_verification_reports_missing_changed_and_unexpected(
    client: TestClient,
) -> None:
    created = _create(client, "Facility compare", _csv(_row("FAC-1"), _row("FAC-2")))
    _migrate(client, created["id"])
    assert _verify(client, created["id"])["verification_status"] == "passed"
    with repository.transaction() as conn:
        conn.execute(
            """
            DELETE FROM target.facilities
            WHERE migration_run_id = %s AND facility_ref = 'FAC-1'
            """,
            (created["id"],),
        )
        conn.execute(
            """
            UPDATE target.facilities
            SET facility_name = 'Changed Clinic'
            WHERE migration_run_id = %s AND facility_ref = 'FAC-2'
            """,
            (created["id"],),
        )
        conn.execute(
            """
            INSERT INTO target.facilities (
                migration_run_id, facility_ref, facility_name, facility_type,
                city, postal_code, phone_number, licensed_on
            ) VALUES (
                %s, 'FAC-EXTRA', 'Extra Site', 'hospital',
                NULL, NULL, NULL, '2001-01-01'
            )
            """,
            (created["id"],),
        )
    found = _verify(client, created["id"])
    assert found["verification_status"] == "issues-found"
    assert found["verification"]["missing"] == 1
    assert found["verification"]["changed"] == 1
    assert found["verification"]["unexpected"] == 1
    assert found["verification"]["matching"] == 0
    issues = _issues(client, created["id"], "verification")
    by_key = {item["record_key"]: item for item in issues if item["current"]}
    assert by_key["FAC-1"]["finding"] == "missing"
    assert by_key["FAC-2"]["finding"] == "changed"
    assert by_key["FAC-2"]["expected_value"] == "North Clinic"
    assert by_key["FAC-2"]["found_value"] == "Changed Clinic"
    assert by_key["FAC-EXTRA"]["finding"] == "unexpected"


def test_a_differently_named_facility_file_uses_the_reviewed_mapping(
    client: TestClient,
) -> None:
    body = (
        "Site ID,Name,Kind,Town,Opened\n"
        "FAC-9,Riverside Clinic,Clinic,Riverside,04/01/2012\n"
    ).encode("utf-8")
    mapping = {
        "profile_id": FACILITY.id,
        "profile_version": FACILITY.version,
        "fields": [
            _binding("facility_ref", "Site ID"),
            _binding("facility_name", "Name"),
            _binding(
                "facility_type",
                "Kind",
                codes_reviewed=True,
                code_values=[{"source_value": "Clinic", "destination_value": "clinic"}],
            ),
            _binding("city", "Town"),
            _binding("postal_code", None, absent=True),
            _binding("phone_number", None, absent=True),
            _binding("licensed_on", "Opened", date_format="MM/DD/YYYY"),
        ],
        "ignored_columns": [],
    }
    review = client.post(
        "/api/mapping-review",
        data={"profile_id": FACILITY.id, "column_mapping": json.dumps(mapping)},
        files=csv_upload(name="sites.csv", body=body),
    )
    assert review.status_code == 200, review.text
    reviewed = review.json()
    assert reviewed["validation"]["accepted"] is True
    assert all(item["destination_field"] != "patient_ref" for item in reviewed["suggestions"])
    assert [field["name"] for field in reviewed["destination_fields"]] == list(FIELDS)
    created = client.post(
        "/api/runs",
        data={
            "name": "Mapped facilities",
            "profile_id": FACILITY.id,
            "column_mapping": json.dumps(mapping),
        },
        files=csv_upload(name="sites.csv", body=body),
    )
    assert created.status_code == 201, created.text
    migrated = _migrate(client, created.json()["id"])
    assert migrated["metrics"]["loaded"] == 1
    verified = _verify(client, created.json()["id"])
    assert verified["verification"]["matching"] == 1


def test_saved_configurations_cannot_cross_destinations(client: TestClient) -> None:
    patient_saved = client.post(
        "/api/configurations",
        json={
            "name": "Patient roster",
            "source_headers": ["MRN", "Last Name", "First Name", "DOB", "Sex", "City Name", "Postal", "Notes"],
            "original_headers": ["MRN", "Last Name", "First Name", "DOB", "Sex", "City Name", "Postal", "Notes"],
            "column_mapping": clinic_mapping(),
        },
    )
    assert patient_saved.status_code == 201, patient_saved.text
    patient_revision = patient_saved.json()["revisions"][0]["id"]
    crossed = client.post(
        "/api/runs",
        data={
            "name": "Wrong destination",
            "profile_id": FACILITY.id,
            "column_mapping": json.dumps(clinic_mapping()),
            "configuration_revision_id": patient_revision,
            "configuration_confirmed": "true",
        },
        files=csv_upload(name="sites.csv", body=_csv(_row("FAC-1"))),
    )
    assert crossed.status_code == 422
    assert "profile-patient-v1" in crossed.json()["detail"]

    facility_mapping = {
        "profile_id": FACILITY.id,
        "profile_version": FACILITY.version,
        "fields": [
            _binding("facility_ref", "Site ID"),
            _binding("facility_name", "Name"),
            _binding(
                "facility_type",
                "Kind",
                codes_reviewed=True,
                code_values=[{"source_value": "clinic", "destination_value": "clinic"}],
            ),
            _binding("city", "Town"),
            _binding("postal_code", None, absent=True),
            _binding("phone_number", None, absent=True),
            _binding("licensed_on", "Opened", date_format="YYYY-MM-DD"),
        ],
        "ignored_columns": [],
    }
    headers = ["Site ID", "Name", "Kind", "Town", "Opened"]
    facility_saved = client.post(
        "/api/configurations",
        json={
            "name": "Facility roster",
            "source_headers": headers,
            "original_headers": headers,
            "column_mapping": facility_mapping,
        },
    )
    assert facility_saved.status_code == 201, facility_saved.text
    facility_revision = facility_saved.json()["revisions"][0]["id"]
    back = client.post(
        "/api/runs",
        data={
            "name": "Patient file with facility configuration",
            "profile_id": PATIENT_PROFILE.id,
            "column_mapping": json.dumps(facility_mapping),
            "configuration_revision_id": facility_revision,
            "configuration_confirmed": "true",
        },
        files=csv_upload(body=patient_csv(patient_row("PAT-1"))),
    )
    assert back.status_code == 422
    assert "profile-facility-v1" in back.json()["detail"]

    unsupported = client.post(
        "/api/configurations",
        json={
            "name": "Unknown field",
            "source_headers": ["Site ID"],
            "original_headers": ["Site ID"],
            "column_mapping": {
                "profile_id": FACILITY.id,
                "profile_version": FACILITY.version,
                "fields": [_binding("patient_ref", "Site ID")],
                "ignored_columns": [],
            },
        },
    )
    assert unsupported.status_code == 422


def test_a_facility_migration_leaves_patient_history_unchanged(client: TestClient) -> None:
    patient = client.post(
        "/api/runs",
        data={"name": "Historical patient", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=patient_csv(patient_row("PAT-KEEP"))),
    )
    assert patient.status_code == 201, patient.text
    patient_id = patient.json()["id"]
    patient_migrated = _migrate(client, patient_id)
    patient_verified = _verify(client, patient_id)
    assert patient_verified["verification_status"] == "passed"
    assert patient_verified["verification"]["matching"] == 1
    patient_hash = _snapshot_hash(patient_id)

    facility = _create(client, "Later facility", _csv(_row("FAC-1")))
    facility_migrated = _migrate(client, facility["id"])
    assert facility_migrated["metrics"]["loaded"] == 1
    assert _verify(client, facility["id"])["verification"]["matching"] == 1

    again = _verify(client, patient_id)
    assert again["metrics"] == patient_migrated["metrics"]
    assert again["verification"] == patient_verified["verification"]
    assert again["profile_id"] == "profile-patient-v1"
    assert _snapshot_hash(patient_id) == patient_hash
    with repository.transaction() as conn:
        patients = conn.execute(
            "SELECT patient_ref, family_name FROM target.patients WHERE migration_run_id = %s",
            (patient_id,),
        ).fetchall()
        facilities = conn.execute(
            "SELECT facility_ref FROM target.facilities WHERE migration_run_id = %s",
            (patient_id,),
        ).fetchall()
    assert [row["patient_ref"] for row in patients] == ["PAT-KEEP"]
    assert facilities == []

    fixture = client.post("/api/runs/run-1042/verify")
    assert fixture.status_code == 200, fixture.text
    body = fixture.json()
    assert body["verification_mode"] == "demonstration"
    assert body["metrics"]["loaded"] == 415
    assert body["verification"]["matching"] == 415
    assert body["profile_id"] == "profile-patient-v1"


def _binding(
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


def _snapshot_hash(run_id: str) -> str:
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
