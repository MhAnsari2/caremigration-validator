"""Saved configuration revisions stay immutable and bound to the runs that confirm them."""

import csv
import json
import threading
from io import StringIO
from pathlib import Path

from fastapi.testclient import TestClient

from app.fixtures import PATIENT_PROFILE
from app.models import ColumnMappingDocument, ConfigurationWrite
from app.operations import revise_configuration
from app.repository import repository
from samples import csv_upload, patient_csv
from test_mapping_api import CLINIC, clinic_mapping

FOLLOWUP = Path(__file__).resolve().parent / "fixtures" / "clinic-roster-followup.csv"
HEADERS = (
    "MRN",
    "Last Name",
    "First Name",
    "DOB",
    "Sex",
    "City Name",
    "Postal",
    "Notes",
)


def _save(client: TestClient, name: str, mapping: dict | None = None, headers=HEADERS):
    return client.post(
        "/api/configurations",
        json={
            "name": name,
            "source_headers": list(headers),
            "original_headers": list(headers),
            "column_mapping": mapping if mapping is not None else clinic_mapping(),
        },
    )


def _apply(
    client: TestClient,
    *,
    name: str,
    body: bytes,
    filename: str,
    revision_id: str | None,
    confirmed: bool,
    mapping: dict | None = None,
):
    data = {
        "name": name,
        "profile_id": PATIENT_PROFILE.id,
    }
    if revision_id is not None:
        data["configuration_revision_id"] = revision_id
        data["configuration_confirmed"] = "true" if confirmed else "false"
    if mapping is not None:
        data["column_mapping"] = json.dumps(mapping)
    return client.post("/api/runs", data=data, files=csv_upload(name=filename, body=body))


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


def _stored_mapping(run_id: str) -> dict:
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


def test_save_reuse_and_keep_the_revision_on_the_run(client: TestClient) -> None:
    saved = _save(client, "Clinic roster")
    assert saved.status_code == 201
    detail = saved.json()
    revision = detail["revisions"][0]
    assert revision["revision_number"] == 1
    assert revision["content_hash"]
    assert revision["source_headers"] == list(HEADERS)
    assert revision["column_mapping"]["ignored_columns"] == ["Notes"]
    absent = {
        field["destination_field"]
        for field in revision["column_mapping"]["fields"]
        if field["absent"]
    }
    assert {"middle_name", "phone_number"} <= absent

    blocked = _apply(
        client,
        name="Unconfirmed",
        body=FOLLOWUP.read_bytes(),
        filename="clinic-roster-followup.csv",
        revision_id=revision["id"],
        confirmed=False,
        mapping=clinic_mapping(),
    )
    assert blocked.status_code == 422
    assert "Confirm" in blocked.json()["detail"]

    created = _apply(
        client,
        name="Follow-up roster",
        body=FOLLOWUP.read_bytes(),
        filename="clinic-roster-followup.csv",
        revision_id=revision["id"],
        confirmed=True,
        mapping=clinic_mapping(),
    )
    assert created.status_code == 201
    run = created.json()
    assert run["configuration_id"] == detail["id"]
    assert run["configuration_revision_id"] == revision["id"]
    assert run["configuration_revision_number"] == 1
    assert run["configuration_content_hash"] == revision["content_hash"]
    assert run["metrics"]["records_read"] == 2
    migrated = client.post(f"/api/runs/{run['id']}/migrate")
    assert migrated.status_code == 200
    metrics = migrated.json()["metrics"]
    assert metrics["records_read"] == (
        metrics["readiness_rejected"]
        + metrics["transformation_rejected"]
        + metrics["blocked_at_load"]
        + metrics["loaded"]
    )
    assert metrics["loaded"] == 2
    verified = client.post(f"/api/runs/{run['id']}/verify")
    assert verified.status_code == 200
    assert verified.json()["verification_status"] == "passed"
    stored = _stored_mapping(run["id"])
    assert stored["configuration_revision_id"] == revision["id"]
    assert stored["column_mapping"]["fields"][4]["date_format"] == "MM/DD/YYYY"


def test_incompatible_headers_and_invalid_configurations_are_rejected(
    client: TestClient,
) -> None:
    saved = _save(client, "Clinic roster")
    revision_id = saved.json()["revisions"][0]["id"]
    incompatible = CLINIC.read_bytes().replace(b"Notes", b"Comment")
    report = client.post(
        f"/api/configurations/{saved.json()['id']}/compatibility",
        data={"profile_id": PATIENT_PROFILE.id},
        files=csv_upload(name="shifted.csv", body=incompatible),
    )
    assert report.status_code == 200
    body = report.json()
    assert body["compatible"] is False
    assert "Notes" in body["missing_columns"]
    assert "Comment" in body["unexpected_columns"]
    before = client.get("/api/runs").json()["total"]
    rejected = _apply(
        client,
        name="Shifted",
        body=incompatible,
        filename="shifted.csv",
        revision_id=revision_id,
        confirmed=True,
        mapping=clinic_mapping(),
    )
    assert rejected.status_code == 422
    assert "not compatible" in rejected.json()["detail"]
    assert client.get("/api/runs").json()["total"] == before

    missing = clinic_mapping()
    missing["fields"] = [
        field
        for field in missing["fields"]
        if field["destination_field"] != "patient_ref"
    ]
    invalid = _save(client, "Broken", missing)
    assert invalid.status_code == 422
    assert "patient_ref" in invalid.json()["detail"]
    blank = _save(client, "   ")
    assert blank.status_code == 422


def test_reordered_headers_and_ignored_columns_reuse_the_saved_revision(
    client: TestClient,
) -> None:
    headers = list(HEADERS) + ["Comment"]
    mapping = clinic_mapping()
    mapping["ignored_columns"] = ["Notes", "Comment"]
    saved = _save(client, "Clinic roster", mapping, headers)
    assert saved.status_code == 201
    revision = saved.json()["revisions"][0]
    reordered = [
        "Comment",
        "Notes",
        "Postal",
        "City Name",
        "Sex",
        "DOB",
        "First Name",
        "Last Name",
        "MRN",
    ]
    rows = [
        ["second file", "rehearsal note", "00002", "Example City", "Female", "01/20/1991", "Nora", "Adeyemi", "CL-200"],
        ["second file", "rehearsal note", "00003", "Example City", "Male", "02/02/1980", "Otto", "Berg", "CL-201"],
    ]
    submitted = clinic_mapping()
    submitted["ignored_columns"] = ["Comment", "Notes"]
    created = _apply(
        client,
        name="Reordered roster",
        body=_csv(reordered, rows),
        filename="reordered.csv",
        revision_id=revision["id"],
        confirmed=True,
        mapping=submitted,
    )
    assert created.status_code == 201, created.text
    run = created.json()
    assert run["configuration_revision_id"] == revision["id"]
    assert run["configuration_content_hash"] == revision["content_hash"]
    migrated = client.post(f"/api/runs/{run['id']}/migrate")
    assert migrated.status_code == 200
    metrics = migrated.json()["metrics"]
    assert metrics["records_read"] == (
        metrics["readiness_rejected"]
        + metrics["transformation_rejected"]
        + metrics["blocked_at_load"]
        + metrics["loaded"]
    )
    assert metrics["loaded"] == 2
    verified = client.post(f"/api/runs/{run['id']}/verify")
    assert verified.status_code == 200
    assert verified.json()["verification_status"] == "passed"
    stored = client.get(f"/api/configurations/{saved.json()['id']}")
    assert stored.status_code == 200
    assert stored.json()["revisions"][0]["column_mapping"]["ignored_columns"] == [
        "Notes",
        "Comment",
    ]


def test_configuration_writes_reject_discovery_header_violations(
    client: TestClient,
) -> None:
    saved = _save(client, "Clinic roster")
    assert saved.status_code == 201
    configuration_id = saved.json()["id"]
    cases = [
        (["MRN", "mrn"], "ambiguous"),
        (["MRN", " "], "empty header"),
        (["Notes\x00"], "null character"),
        ([f"c{index}" for index in range(201)], "200"),
    ]
    for headers, fragment in cases:
        created = _save(client, "Rejected", headers=headers)
        assert created.status_code == 422
        assert fragment in created.json()["detail"]
        revised = client.post(
            f"/api/configurations/{configuration_id}/revisions",
            json={
                "name": "Rejected revision",
                "source_headers": headers,
                "original_headers": headers,
                "column_mapping": clinic_mapping(),
            },
        )
        assert revised.status_code == 422
        assert fragment in revised.json()["detail"]
    assert client.get(f"/api/configurations/{configuration_id}").json()["revisions"][0][
        "revision_number"
    ] == 1


def _csv(headers: list[str], rows: list[list[str]]) -> bytes:
    buffer = StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(headers)
    writer.writerows(rows)
    return buffer.getvalue().encode()


def test_duplicate_and_revise_keep_the_previous_revision(client: TestClient) -> None:
    saved = _save(client, "Clinic roster")
    detail = saved.json()
    configuration_id = detail["id"]
    first = detail["revisions"][0]
    same = _save(client, "Clinic roster")
    assert same.status_code == 201
    assert same.json()["id"] != configuration_id
    unchanged = client.post(
        f"/api/configurations/{configuration_id}/revisions",
        json={
            "name": "Clinic roster",
            "source_headers": list(HEADERS),
            "original_headers": list(HEADERS),
            "column_mapping": clinic_mapping(),
        },
    )
    assert unchanged.status_code == 409

    revised_mapping = clinic_mapping()
    for field in revised_mapping["fields"]:
        if field["destination_field"] == "date_of_birth":
            field["date_format"] = "DD/MM/YYYY"
    revised = client.post(
        f"/api/configurations/{configuration_id}/revisions",
        json={
            "name": "Clinic roster",
            "source_headers": list(HEADERS),
            "original_headers": list(HEADERS),
            "column_mapping": revised_mapping,
        },
    )
    assert revised.status_code == 201
    revisions = revised.json()["revisions"]
    assert [item["revision_number"] for item in revisions] == [1, 2]
    assert revisions[0]["content_hash"] == first["content_hash"]
    assert revisions[0]["column_mapping"]["fields"][4]["date_format"] == "MM/DD/YYYY"
    assert revisions[1]["content_hash"] != first["content_hash"]
    assert revisions[1]["parent_revision_id"] == first["id"]
    change = revisions[1]["difference_from_previous"]
    assert change["content_changed"] is True
    assert any(
        item["destination_field"] == "date_of_birth" and item["aspect"] == "date_format"
        for item in change["field_changes"]
    )

    copied = client.post(
        f"/api/configurations/{configuration_id}/duplicate",
        json={"name": "Clinic roster copy", "revision_id": first["id"]},
    )
    assert copied.status_code == 201
    copy = copied.json()
    assert copy["id"] != configuration_id
    assert copy["revisions"][0]["content_hash"] == first["content_hash"]
    assert copy["revisions"][0]["copied_from_revision_id"] == first["id"]
    assert copy["revisions"][0]["revision_number"] == 1

    audit = client.get(f"/api/configurations/{configuration_id}/audit")
    assert audit.status_code == 200
    events = audit.json()["items"]
    assert [item["event_type"] for item in events] == [
        "configuration_created",
        "configuration_revised",
    ]
    assert events[0]["revision_id"] == first["id"]
    assert events[1]["revision_id"] == revisions[1]["id"]
    assert "person" not in events[0]["summary"].lower()


def test_concurrent_revisions_are_both_stored(client: TestClient) -> None:
    saved = _save(client, "Clinic roster")
    configuration_id = saved.json()["id"]
    barrier = threading.Barrier(2)
    results: list[object] = []

    def revise(name: str, date_format: str) -> None:
        mapping = clinic_mapping()
        for field in mapping["fields"]:
            if field["destination_field"] == "date_of_birth":
                field["date_format"] = date_format
        body = ConfigurationWrite(
            name=name,
            source_headers=list(HEADERS),
            original_headers=list(HEADERS),
            column_mapping=ColumnMappingDocument.model_validate(mapping),
        )
        barrier.wait(timeout=5)
        try:
            results.append(revise_configuration(configuration_id, body))
        except Exception as error:  # noqa: BLE001 - the test records either outcome
            results.append(error)

    threads = [
        threading.Thread(target=revise, args=("Clinic roster A", "MM/DD/YYYY")),
        threading.Thread(target=revise, args=("Clinic roster B", "DD/MM/YYYY")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert len(results) == 2
    assert all(not isinstance(item, Exception) for item in results), results
    detail = client.get(f"/api/configurations/{configuration_id}")
    numbers = [item["revision_number"] for item in detail.json()["revisions"]]
    assert numbers == [1, 2, 3]
    names = {item["name"] for item in detail.json()["revisions"]}
    assert names == {"Clinic roster", "Clinic roster A", "Clinic roster B"}


def test_revisions_are_immutable_and_historical_runs_stay_put(client: TestClient) -> None:
    historical = client.get("/api/runs/run-1043")
    assert historical.status_code == 200
    assert historical.json()["configuration_revision_id"] is None
    strict = client.post(
        "/api/runs",
        data={"name": "Strict profile", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(body=patient_csv()),
    )
    assert strict.status_code == 201
    assert strict.json()["configuration_revision_id"] is None

    saved = _save(client, "Clinic roster")
    revision = saved.json()["revisions"][0]
    created = _apply(
        client,
        name="Original roster",
        body=CLINIC.read_bytes(),
        filename="clinic-roster.csv",
        revision_id=revision["id"],
        confirmed=True,
        mapping=clinic_mapping(),
    )
    assert created.status_code == 201
    run_id = created.json()["id"]
    migrated = client.post(f"/api/runs/{run_id}/migrate")
    assert migrated.status_code == 200
    verified = client.post(f"/api/runs/{run_id}/verify")
    assert verified.status_code == 200
    before_metrics = verified.json()["metrics"]
    before_verification = verified.json()["verification"]
    before_hash = _snapshot_hash(run_id)
    before_mapping = _stored_mapping(run_id)

    revised_mapping = clinic_mapping()
    for field in revised_mapping["fields"]:
        if field["destination_field"] == "administrative_sex":
            field["code_values"] = [
                {"source_value": "Female", "destination_value": "U"},
                {"source_value": "Male", "destination_value": "U"},
            ]
    revised = client.post(
        f"/api/configurations/{saved.json()['id']}/revisions",
        json={
            "name": "Clinic roster",
            "source_headers": list(HEADERS),
            "original_headers": list(HEADERS),
            "column_mapping": revised_mapping,
        },
    )
    assert revised.status_code == 201
    assert revised.json()["revisions"][1]["id"] != revision["id"]

    with repository.transaction() as conn:
        updated = conn.execute(
            """
            UPDATE application.configuration_revisions
            SET name = %s
            WHERE id = %s
            """,
            ("Changed after the fact", revision["id"]),
        )
        deleted = conn.execute(
            "DELETE FROM application.configuration_revisions WHERE id = %s",
            (revision["id"],),
        )
        assert updated.rowcount == 0
        assert deleted.rowcount == 0

    again = client.get(f"/api/runs/{run_id}")
    assert again.status_code == 200
    body = again.json()
    assert body["metrics"] == before_metrics
    assert body["verification"] == before_verification
    assert body["configuration_revision_id"] == revision["id"]
    assert body["configuration_content_hash"] == revision["content_hash"]
    assert _snapshot_hash(run_id) == before_hash
    assert _stored_mapping(run_id) == before_mapping
    reverified = client.post(f"/api/runs/{run_id}/verify")
    assert reverified.status_code == 200
    assert reverified.json()["verification"] == before_verification
    assert _snapshot_hash(run_id) == before_hash
    stored = client.get(f"/api/configurations/{saved.json()['id']}")
    assert stored.json()["revisions"][0]["name"] == "Clinic roster"
    assert stored.json()["revisions"][0]["column_mapping"]["fields"][5]["code_values"][0][
        "destination_value"
    ] == "F"
