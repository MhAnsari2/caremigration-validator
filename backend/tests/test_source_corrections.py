"""Source corrections keep the original run and rerun the existing pipeline."""

import json

from fastapi.testclient import TestClient

from app.fixtures import PATIENT_PROFILE, RUNS
from app.profiles import find_profile
from app.repository import repository
from samples import csv_upload, patient_csv, patient_row
from test_mapping_api import clinic_mapping

FACILITY = find_profile("profile-facility-v1")
assert FACILITY is not None


def _snapshot_hash(run_id: str) -> str | None:
    with repository.transaction() as conn:
        row = conn.execute(
            """
            SELECT content_hash
            FROM application.expectation_snapshots
            WHERE run_id = %s
            """,
            (run_id,),
        ).fetchone()
    if row is None:
        return None
    return row["content_hash"]


def _stored_value(run_id: str, record_number: int, field_name: str) -> str:
    with repository.transaction() as conn:
        row = conn.execute(
            """
            SELECT fields
            FROM application.source_records
            WHERE run_id = %s AND record_number = %s
            """,
            (run_id, record_number),
        ).fetchone()
    assert row is not None
    for item in row["fields"]:
        if item["name"] == field_name:
            return item["value"]
    raise AssertionError(field_name)


def _patient_count(run_id: str) -> int:
    with repository.transaction() as conn:
        row = conn.execute(
            """
            SELECT count(*) AS n
            FROM target.patients
            WHERE migration_run_id = %s
            """,
            (run_id,),
        ).fetchone()
    return int(row["n"])


def _facility_count(run_id: str) -> int:
    with repository.transaction() as conn:
        row = conn.execute(
            """
            SELECT count(*) AS n
            FROM target.facilities
            WHERE migration_run_id = %s
            """,
            (run_id,),
        ).fetchone()
    return int(row["n"])


def _mapping_row(run_id: str) -> dict:
    with repository.transaction() as conn:
        row = conn.execute(
            """
            SELECT column_mapping, configuration_id, configuration_revision_id,
                   configuration_content_hash
            FROM application.source_batches
            WHERE run_id = %s
            """,
            (run_id,),
        ).fetchone()
    assert row is not None
    return row


def _revision_count() -> int:
    with repository.transaction() as conn:
        row = conn.execute(
            "SELECT count(*) AS n FROM application.configuration_revisions"
        ).fetchone()
    return int(row["n"])


def _correction(record_number: int, field_name: str, original: str, corrected: str, reason: str):
    return {
        "record_number": record_number,
        "field_name": field_name,
        "original_value": original,
        "corrected_value": corrected,
        "reason": reason,
    }


def _put(client: TestClient, run_id: str, generation: int, item: dict):
    return client.put(
        f"/api/runs/{run_id}/corrections",
        json={"expected_generation": generation, "items": [item]},
    )


def _invariant(run: dict) -> None:
    metrics = run["metrics"]
    assert metrics["records_read"] == (
        metrics["readiness_rejected"]
        + metrics["transformation_rejected"]
        + metrics["blocked_at_load"]
        + metrics["loaded"]
    )


def test_rejected_patient_is_corrected_migrated_and_verified(client: TestClient) -> None:
    historical = client.get("/api/runs/run-1042")
    assert historical.status_code == 200
    historical_body = historical.json()
    created = client.post(
        "/api/runs",
        data={"name": "Ward correction", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(
            name="ward.csv",
            body=patient_csv(
                patient_row("PAT-1"),
                patient_row("PAT-2", given_name=""),
            ),
        ),
    )
    assert created.status_code == 201, created.text
    parent_id = created.json()["id"]
    migrated = client.post(f"/api/runs/{parent_id}/migrate")
    assert migrated.status_code == 200, migrated.text
    assert migrated.json()["metrics"]["readiness_rejected"] == 1
    assert migrated.json()["metrics"]["loaded"] == 1
    verified = client.post(f"/api/runs/{parent_id}/verify")
    assert verified.status_code == 200, verified.text
    assert verified.json()["verification_status"] == "passed"
    assert verified.json()["verification"]["matching"] == 1
    assert verified.json()["metrics"]["loaded"] == 1
    parent_hash = _snapshot_hash(parent_id)
    assert parent_hash is not None
    assert _stored_value(parent_id, 2, "given_name") == ""
    assert _patient_count(parent_id) == 1

    saved = _put(
        client,
        parent_id,
        0,
        _correction(2, "given_name", "", "Ada", "The given name was supplied after review."),
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["generation"] == 1
    assert saved.json()["applied_run_id"] is None
    assert saved.json()["items"][0]["source_line"] >= 2
    assert saved.json()["items"][0]["original_value"] == ""

    issues = client.get(f"/api/runs/{parent_id}/issues", params={"limit": 200})
    readiness = next(item for item in issues.json()["items"] if item["phase"] == "readiness")
    noted = client.patch(
        f"/api/issues/{readiness['id']}",
        json={"resolution": "confirmed-defect", "note": "Reviewed. This note is not a correction."},
    )
    assert noted.status_code == 200, noted.text
    after_note = client.get(f"/api/runs/{parent_id}/corrections")
    assert after_note.json()["generation"] == 1
    assert after_note.json()["items"][0]["corrected_value"] == "Ada"
    context = client.get(
        f"/api/runs/{parent_id}/correction-context",
        params={"issue_id": readiness["id"]},
    )
    assert context.status_code == 200, context.text
    match = context.json()["matches"][0]
    assert match["suggested_field"] == "given_name"
    assert match["suggested_value"] == ""

    stale_apply = client.post(
        f"/api/runs/{parent_id}/revised-runs",
        json={"generation": 2},
    )
    assert stale_apply.status_code == 409

    revised = client.post(
        f"/api/runs/{parent_id}/revised-runs",
        json={"generation": 1},
    )
    assert revised.status_code == 201, revised.text
    payload = revised.json()
    child = payload["run"]
    assert payload["migration_started"] is True
    assert payload["source_run_id"] == parent_id
    assert child["revised_from_run_id"] == parent_id
    assert child["correction_generation"] == 1
    assert child["verification_status"] == "not-run"
    assert child["status"] == "migrated"
    assert child["metrics"]["loaded"] == 2
    assert child["metrics"]["readiness_rejected"] == 0
    _invariant(child)
    repeated = client.post(
        f"/api/runs/{parent_id}/revised-runs",
        json={"generation": 1},
    )
    assert repeated.status_code == 409

    checked = client.post(f"/api/runs/{child['id']}/verify")
    assert checked.status_code == 200, checked.text
    assert checked.json()["verification_status"] == "passed"
    assert checked.json()["verification"]["matching"] == 2
    assert checked.json()["verification"]["missing"] == 0
    assert checked.json()["metrics"]["loaded"] == 2
    assert checked.json()["metrics"]["records_read"] == 2

    parent = client.get(f"/api/runs/{parent_id}").json()
    assert parent["status"] == "migrated"
    assert parent["metrics"]["loaded"] == 1
    assert parent["verification"]["matching"] == 1
    assert parent["verification_status"] == "passed"
    assert parent["revised_from_run_id"] is None
    assert _snapshot_hash(parent_id) == parent_hash
    assert _snapshot_hash(child["id"]) not in (None, parent_hash)
    assert _stored_value(parent_id, 2, "given_name") == ""
    assert _stored_value(child["id"], 2, "given_name") == "Ada"
    assert _patient_count(parent_id) == 1
    assert _patient_count(child["id"]) == 2
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE application.revised_inputs
            SET content_hash = %s
            WHERE id = %s
            """,
            ("0" * 64, payload["revised_input_id"]),
        )
        conn.execute(
            """
            DELETE FROM application.revised_input_corrections
            WHERE revised_input_id = %s
            """,
            (payload["revised_input_id"],),
        )
        stored = conn.execute(
            """
            SELECT content_hash,
                   (SELECT count(*) FROM application.revised_input_corrections
                    WHERE revised_input_id = %s) AS corrections
            FROM application.revised_inputs
            WHERE id = %s
            """,
            (payload["revised_input_id"], payload["revised_input_id"]),
        ).fetchone()
    assert stored["content_hash"] != "0" * 64
    assert stored["corrections"] == 1

    parent_audit = client.get(f"/api/runs/{parent_id}/audit").json()["items"]
    kinds = [item["event_type"] for item in parent_audit]
    assert "correction_draft_saved" in kinds
    assert "revised_run_created" in kinds
    assert "resolution_changed" in kinds
    revised_event = next(item for item in parent_audit if item["event_type"] == "revised_run_created")
    assert revised_event["new_values"]["revised_run_id"] == child["id"]
    assert "was not modified" in revised_event["summary"]
    unchanged = client.get("/api/runs/run-1042").json()
    assert unchanged["metrics"] == historical_body["metrics"]
    assert unchanged["verification_status"] == historical_body["verification_status"]
    assert next(item.id for item in RUNS if item.id == "run-1042") == "run-1042"


def test_invalid_and_stale_corrections_do_not_change_the_run(client: TestClient) -> None:
    created = client.post(
        "/api/runs",
        data={"name": "Invalid corrections", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=patient_csv(patient_row("PAT-3", given_name=""))),
    )
    assert created.status_code == 201, created.text
    run_id = created.json()["id"]
    assert _put(
        client, run_id, 0, _correction(1, "given_name", "someone-else", "Ada", "Wrong original.")
    ).status_code == 409
    assert _put(
        client, run_id, 0, _correction(1, "given_name", "", "", "This does not change the value.")
    ).status_code == 422
    assert _put(
        client, run_id, 0, _correction(1, "given_name", "", "Ada", "  ")
    ).status_code == 422
    assert _put(
        client, run_id, 0, _correction(1, "not_a_field", "", "Ada", "Unknown field.")
    ).status_code == 422
    assert _put(
        client, run_id, 0, _correction(9, "given_name", "", "Ada", "Missing record.")
    ).status_code == 422
    fixture = _put(
        client,
        "run-1042",
        0,
        _correction(1, "given_name", "", "Ada", "Fixtures have no stored source."),
    )
    assert fixture.status_code == 409
    saved = _put(
        client, run_id, 0, _correction(1, "given_name", "", "Ada", "Supply the given name.")
    )
    assert saved.status_code == 200, saved.text
    same = _put(
        client, run_id, 1, _correction(1, "given_name", "", "Ada", "Supply the given name.")
    )
    assert same.status_code == 409
    mismatch = _put(
        client, run_id, 0, _correction(1, "given_name", "", "Ann", "A different replacement.")
    )
    assert mismatch.status_code == 409
    assert client.get(f"/api/runs/{run_id}/corrections").json()["generation"] == 1
    assert _stored_value(run_id, 1, "given_name") == ""
    assert client.get(f"/api/runs/{run_id}").json()["status"] == "readiness-blocked"


def test_a_correction_that_still_fails_is_not_reported_as_success(client: TestClient) -> None:
    created = client.post(
        "/api/runs",
        data={"name": "Still excluded", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(
            body=patient_csv(
                patient_row("PAT-4"),
                patient_row("PAT-5", given_name=""),
            ),
        ),
    )
    assert created.status_code == 201, created.text
    run_id = created.json()["id"]
    assert client.post(f"/api/runs/{run_id}/migrate").status_code == 200
    saved = _put(
        client,
        run_id,
        0,
        _correction(
            2,
            "given_name",
            "",
            "A" * 41,
            "This value is still longer than the destination allows.",
        ),
    )
    assert saved.status_code == 200, saved.text
    revised = client.post(f"/api/runs/{run_id}/revised-runs", json={"generation": 1})
    assert revised.status_code == 201, revised.text
    child = revised.json()["run"]
    assert revised.json()["migration_started"] is True
    assert child["verification_status"] == "not-run"
    assert child["metrics"]["loaded"] == 1
    assert child["metrics"]["transformation_rejected"] == 1
    _invariant(child)
    assert child["status"] == "migrated"


def test_facility_rejection_is_corrected_and_verified(client: TestClient) -> None:
    fields = FACILITY.source_field_names
    values = {
        "facility_ref": "FAC-1",
        "facility_name": "",
        "facility_type": "clinic",
        "city": "Example City",
        "postal_code": "SYN-100",
        "phone_number": "000-000-0000",
        "licensed_on": "2012-04-01",
    }
    body = (
        ",".join(fields)
        + "\n"
        + ",".join(values[name] for name in fields)
        + "\n"
    ).encode("utf-8")
    created = client.post(
        "/api/runs",
        data={"name": "Facility correction", "profile_id": FACILITY.id},
        files=csv_upload(name="facilities.csv", body=body),
    )
    assert created.status_code == 201, created.text
    parent_id = created.json()["id"]
    assert created.json()["status"] == "readiness-blocked"
    assert client.post(f"/api/runs/{parent_id}/migrate").status_code == 409
    saved = _put(
        client,
        parent_id,
        0,
        _correction(
            1,
            "facility_name",
            "",
            "North Clinic",
            "The facility name was supplied after review.",
        ),
    )
    assert saved.status_code == 200, saved.text
    revised = client.post(f"/api/runs/{parent_id}/revised-runs", json={"generation": 1})
    assert revised.status_code == 201, revised.text
    child = revised.json()["run"]
    assert child["profile_id"] == "profile-facility-v1"
    assert child["metrics"]["loaded"] == 1
    assert child["verification_status"] == "not-run"
    _invariant(child)
    checked = client.post(f"/api/runs/{child['id']}/verify")
    assert checked.status_code == 200, checked.text
    assert checked.json()["verification_status"] == "passed"
    assert checked.json()["verification"]["matching"] == 1
    assert checked.json()["verification_mode"] == "independent"
    parent = client.get(f"/api/runs/{parent_id}").json()
    assert parent["status"] == "readiness-blocked"
    assert parent["metrics"]["loaded"] == 0
    assert _snapshot_hash(parent_id) is None
    assert _stored_value(parent_id, 1, "facility_name") == ""
    assert _stored_value(child["id"], 1, "facility_name") == "North Clinic"
    assert _facility_count(parent_id) == 0
    assert _facility_count(child["id"]) == 1


def test_mapping_and_configuration_revision_stay_on_the_original_run(client: TestClient) -> None:
    mapping = clinic_mapping()
    saved = client.post(
        "/api/configurations",
        json={
            "name": "Clinic correction",
            "source_headers": ["MRN", "Last Name", "First Name", "DOB", "Sex", "City Name", "Postal", "Notes"],
            "original_headers": ["MRN", "Last Name", "First Name", "DOB", "Sex", "City Name", "Postal", "Notes"],
            "column_mapping": mapping,
        },
    )
    assert saved.status_code == 201, saved.text
    revision_id = saved.json()["revisions"][0]["id"]
    revisions_before = _revision_count()
    source = "\n".join(
        [
            "MRN,Last Name,First Name,DOB,Sex,City Name,Postal,Notes",
            "CL-100,Ng,Mina,04/12/1988,Female,Example City,00001,note",
            "CL-101,Okoye,Sam,11/03/1979,Other,Example City,00002,note",
        ]
    ).encode("utf-8")
    created = client.post(
        "/api/runs",
        data={
            "name": "Mapped correction",
            "profile_id": PATIENT_PROFILE.id,
            "column_mapping": json.dumps(mapping),
            "configuration_revision_id": revision_id,
            "configuration_confirmed": "true",
        },
        files=csv_upload(name="clinic.csv", body=source),
    )
    assert created.status_code == 201, created.text
    parent_id = created.json()["id"]
    assert created.json()["configuration_revision_id"] == revision_id
    migrated = client.post(f"/api/runs/{parent_id}/migrate")
    assert migrated.status_code == 200, migrated.text
    assert migrated.json()["metrics"]["loaded"] == 1
    assert migrated.json()["metrics"]["transformation_rejected"] == 1
    parent_hash = _snapshot_hash(parent_id)
    stored_before = _mapping_row(parent_id)
    corrected = _put(
        client,
        parent_id,
        0,
        _correction(2, "Sex", "Other", "Female", "Use the reviewed Female code."),
    )
    assert corrected.status_code == 200, corrected.text
    revised = client.post(f"/api/runs/{parent_id}/revised-runs", json={"generation": 1})
    assert revised.status_code == 201, revised.text
    child = revised.json()["run"]
    assert child["configuration_revision_id"] == revision_id
    assert child["configuration_content_hash"] == created.json()["configuration_content_hash"]
    assert child["metrics"]["loaded"] == 2
    assert child["verification_status"] == "not-run"
    _invariant(child)
    checked = client.post(f"/api/runs/{child['id']}/verify")
    assert checked.json()["verification_status"] == "passed"
    assert checked.json()["verification"]["matching"] == 2
    assert _mapping_row(parent_id)["column_mapping"] == stored_before["column_mapping"]
    assert _mapping_row(parent_id)["configuration_revision_id"] == revision_id
    assert _mapping_row(child["id"])["column_mapping"] == stored_before["column_mapping"]
    assert _mapping_row(child["id"])["configuration_revision_id"] == revision_id
    assert _revision_count() == revisions_before
    assert _snapshot_hash(parent_id) == parent_hash
    assert _stored_value(parent_id, 2, "Sex") == "Other"
    assert _stored_value(child["id"], 2, "Sex") == "Female"


def test_record_1_business_key_uses_stored_provenance(client: TestClient) -> None:
    created = client.post(
        "/api/runs",
        data={"name": "Key named record-1", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(
            name="record-key.csv",
            body=patient_csv(
                patient_row("", given_name="Mina"),
                patient_row("record-1", given_name=""),
            ),
        ),
    )
    assert created.status_code == 201, created.text
    run_id = created.json()["id"]
    issues = client.get(f"/api/runs/{run_id}/issues", params={"limit": 50}).json()["items"]
    blank = next(item for item in issues if item["field"] == "patient_ref")
    named = next(item for item in issues if item["field"] == "given_name")
    assert blank["record_key"] == "record-1"
    assert named["record_key"] == "record-1"
    assert blank["record_number"] == 1
    assert named["record_number"] == 2
    blank_match = client.get(
        f"/api/runs/{run_id}/correction-context", params={"issue_id": blank["id"]}
    ).json()
    named_match = client.get(
        f"/api/runs/{run_id}/correction-context", params={"issue_id": named["id"]}
    ).json()
    assert [item["record_number"] for item in blank_match["matches"]] == [1]
    assert [item["record_number"] for item in named_match["matches"]] == [2]
    assert named_match["matches"][0]["suggested_field"] == "given_name"
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE application.issues
            SET record_number = NULL, source_line = NULL
            WHERE run_id = %s
            """,
            (run_id,),
        )
    ambiguous = client.get(
        f"/api/runs/{run_id}/correction-context", params={"issue_id": named["id"]}
    )
    assert ambiguous.status_code == 200, ambiguous.text
    assert ambiguous.json()["matches"] == []
    assert "no record was selected" in ambiguous.json()["message"].lower()


def test_duplicate_keys_are_returned_for_an_explicit_choice(client: TestClient) -> None:
    created = client.post(
        "/api/runs",
        data={"name": "Duplicate key choice", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(
            name="duplicates.csv",
            body=patient_csv(
                patient_row("PAT-SAME", given_name=""),
                patient_row("PAT-SAME", given_name=""),
            ),
        ),
    )
    assert created.status_code == 201, created.text
    run_id = created.json()["id"]
    issues = client.get(f"/api/runs/{run_id}/issues", params={"limit": 50}).json()["items"]
    given = [item for item in issues if item["field"] == "given_name"]
    assert {item["record_number"] for item in given} == {1, 2}
    with repository.transaction() as conn:
        conn.execute(
            """
            UPDATE application.issues
            SET record_number = NULL, source_line = NULL
            WHERE run_id = %s
            """,
            (run_id,),
        )
    context = client.get(
        f"/api/runs/{run_id}/correction-context",
        params={"issue_id": given[0]["id"]},
    )
    assert context.status_code == 200, context.text
    numbers = [item["record_number"] for item in context.json()["matches"]]
    lines = [item["source_line"] for item in context.json()["matches"]]
    assert numbers == [1, 2]
    assert lines == [2, 3]
    assert "choose the record number" in context.json()["message"].lower()


def test_a_saved_draft_can_be_cleared_and_cannot_be_applied(client: TestClient) -> None:
    created = client.post(
        "/api/runs",
        data={"name": "Clear draft", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(
            name="clear.csv",
            body=patient_csv(patient_row("PAT-1", given_name="")),
        ),
    )
    assert created.status_code == 201, created.text
    run_id = created.json()["id"]
    saved = _put(
        client,
        run_id,
        0,
        _correction(1, "given_name", "", "Ada", "Supply the given name."),
    )
    assert saved.status_code == 200, saved.text
    stale = client.put(
        f"/api/runs/{run_id}/corrections",
        json={"expected_generation": 0, "items": []},
    )
    assert stale.status_code == 409
    cleared = client.put(
        f"/api/runs/{run_id}/corrections",
        json={"expected_generation": 1, "items": []},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["generation"] == 2
    assert cleared.json()["items"] == []
    assert cleared.json()["applied_run_id"] is None
    again = client.put(
        f"/api/runs/{run_id}/corrections",
        json={"expected_generation": 2, "items": []},
    )
    assert again.status_code == 409
    refused = client.post(f"/api/runs/{run_id}/revised-runs", json={"generation": 2})
    assert refused.status_code == 409
    assert "empty" in refused.json()["detail"].lower()
    assert _stored_value(run_id, 1, "given_name") == ""
    audit = client.get(f"/api/runs/{run_id}/audit").json()["items"]
    cleared_event = next(
        item for item in audit if item["event_type"] == "correction_draft_saved" and "cleared" in item["summary"]
    )
    assert cleared_event["new_values"]["generation"] == 2
    assert cleared_event["new_values"]["corrections"] == []
    assert cleared_event["previous_values"]["generation"] == 1


def test_an_empty_replacement_is_checked_by_the_existing_pipeline(client: TestClient) -> None:
    created = client.post(
        "/api/runs",
        data={"name": "Empty replacement", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(name="empty.csv", body=patient_csv(patient_row("PAT-1"))),
    )
    assert created.status_code == 201, created.text
    run_id = created.json()["id"]
    saved = _put(
        client,
        run_id,
        0,
        _correction(1, "given_name", "Ada", "", "Clear the given name for a readiness check."),
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["items"][0]["corrected_value"] == ""
    revised = client.post(f"/api/runs/{run_id}/revised-runs", json={"generation": 1})
    assert revised.status_code == 201, revised.text
    body = revised.json()
    child = body["run"]
    assert body["migration_started"] is False
    assert child["status"] == "readiness-blocked"
    assert child["metrics"]["readiness_rejected"] == 1
    assert child["metrics"]["loaded"] == 0
    assert child["verification_status"] == "not-run"
    _invariant(child)
    assert _stored_value(run_id, 1, "given_name") == "Ada"
    assert _stored_value(child["id"], 1, "given_name") == ""
    assert _patient_count(run_id) == 0
    assert _patient_count(child["id"]) == 0
