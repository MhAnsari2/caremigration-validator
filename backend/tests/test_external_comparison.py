"""External CSV comparison against the stored expectation snapshot."""

import json

from fastapi.testclient import TestClient

from app.profiles import find_profile, patient_profile
from app.repository import repository
from samples import FIELDS, csv_upload, patient_csv, patient_row

PATIENT = patient_profile()
FACILITY = find_profile("profile-facility-v1")
assert FACILITY is not None


def _mapping(profile, *, empty_is_null=True, null_token=None, columns=None, ignored=None, date_format="YYYY-MM-DD"):
    columns = columns or {}
    fields = []
    for field in profile.target_fields:
        source = columns.get(field.name, field.name)
        absent = source is None
        fields.append(
            {
                "destination_field": field.name,
                "source_column": None if absent else source,
                "absent": absent,
                "date_format": None if absent or field.type_name != "date" else date_format,
            }
        )
    return {
        "profile_id": profile.id,
        "profile_version": profile.version,
        "empty_is_null": empty_is_null,
        "null_token": null_token,
        "fields": fields,
        "ignored_columns": list(ignored or []),
    }


def _csv(headers: list[str], rows: list[dict[str, str]]) -> bytes:
    lines = [",".join(headers)]
    for row in rows:
        lines.append(",".join(row.get(header, "") for header in headers))
    return ("\n".join(lines) + "\n").encode("utf-8")


def _patient_headers() -> list[str]:
    return list(FIELDS)


def _patient_export(*rows: dict[str, str]) -> bytes:
    headers = _patient_headers()
    base = {
        "patient_ref": "PAT-1",
        "family_name": "Northgate",
        "given_name": "Ada",
        "middle_name": "",
        "date_of_birth": "1984-03-02",
        "administrative_sex": "F",
        "postal_code": "SYN-100",
        "city": "Example City",
        "phone_number": "000-000-0000",
    }
    built = []
    for row in rows:
        item = dict(base)
        item.update(row)
        built.append(item)
    return _csv(headers, built)


def _create(client: TestClient, name: str, body: bytes, profile_id: str = PATIENT.id) -> dict:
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


def _compare(client: TestClient, run_id: str, body: bytes, mapping: dict, name: str = "export.csv"):
    return client.post(
        f"/api/runs/{run_id}/external-comparison",
        data={"export_mapping": json.dumps(mapping)},
        files={"source": (name, body, "text/csv")},
    )


def _fingerprint(run_id: str) -> dict:
    with repository.transaction() as conn:
        snapshot = repository.fetch_snapshot_content_hash(conn, run_id)
        patients = conn.execute(
            "SELECT count(*) AS n FROM target.patients WHERE migration_run_id = %s",
            (run_id,),
        ).fetchone()["n"]
        facilities = conn.execute(
            "SELECT count(*) AS n FROM target.facilities WHERE migration_run_id = %s",
            (run_id,),
        ).fetchone()["n"]
        metrics = conn.execute(
            """
            SELECT records_read, readiness_rejected, transformation_rejected,
                   blocked_at_load, loaded, verification_status
            FROM application.runs WHERE id = %s
            """,
            (run_id,),
        ).fetchone()
    return {
        "snapshot": snapshot,
        "patients": patients,
        "facilities": facilities,
        "metrics": dict(metrics),
    }


def test_exact_patient_export_matches_without_changing_the_migration(client: TestClient) -> None:
    created = _create(client, "external exact", patient_csv(patient_row("PAT-1")))
    migrated = _migrate(client, created["id"])
    before = _fingerprint(created["id"])
    response = _compare(
        client,
        created["id"],
        _patient_export({"patient_ref": "PAT-1"}),
        _mapping(PATIENT),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    external = body["external_comparison"]
    assert external["latest_attempt"]["outcome"] == "passed"
    assert external["latest_attempt"]["comparison_source"] == "external-csv"
    assert external["latest_attempt"]["metrics"]["matching"] == 1
    assert external["latest_attempt"]["metrics"]["missing"] == 0
    assert external["last_completed"]["content_hash"] == external["latest_attempt"]["content_hash"]
    assert body["verification_status"] == "not-run"
    assert body["metrics"] == migrated["metrics"]
    assert _fingerprint(created["id"]) == before

    verified = client.post(f"/api/runs/{created['id']}/verify")
    assert verified.status_code == 200, verified.text
    assert verified.json()["verification_status"] == "passed"
    assert verified.json()["external_comparison"]["latest_attempt"]["outcome"] == "passed"
    assert _fingerprint(created["id"])["patients"] == before["patients"]
    assert _fingerprint(created["id"])["snapshot"] == before["snapshot"]


def test_patient_export_reports_missing_changed_and_unexpected(client: TestClient) -> None:
    created = _create(
        client,
        "external differences",
        patient_csv(patient_row("PAT-1"), patient_row("PAT-2", given_name="Bea")),
    )
    _migrate(client, created["id"])
    before = _fingerprint(created["id"])
    export = _patient_export(
        {"patient_ref": "PAT-1", "given_name": "Changed"},
        {"patient_ref": "PAT-9"},
    )
    response = _compare(client, created["id"], export, _mapping(PATIENT))
    assert response.status_code == 200, response.text
    metrics = response.json()["external_comparison"]["latest_attempt"]["metrics"]
    assert metrics["matching"] == 0
    assert metrics["missing"] == 1
    assert metrics["changed"] == 1
    assert metrics["unexpected"] == 1
    issues = client.get(
        f"/api/runs/{created['id']}/issues",
        params={"phase": "external-comparison"},
    )
    assert issues.status_code == 200
    findings = {item["finding"] for item in issues.json()["items"]}
    assert findings == {"missing", "changed", "unexpected"}
    assert all("exported" in item["explanation"] for item in issues.json()["items"])
    internal = client.get(
        f"/api/runs/{created['id']}/issues", params={"phase": "verification"}
    )
    assert internal.json()["items"] == []
    assert _fingerprint(created["id"]) == before


def test_failed_export_keeps_the_completed_comparison_and_review(client: TestClient) -> None:
    created = _create(client, "external failure", patient_csv(patient_row("PAT-1")))
    _migrate(client, created["id"])
    exact = _compare(
        client, created["id"], _patient_export({"patient_ref": "PAT-1"}), _mapping(PATIENT)
    )
    assert exact.status_code == 200, exact.text
    changed = _compare(
        client,
        created["id"],
        _patient_export({"patient_ref": "PAT-1", "given_name": "Changed"}),
        _mapping(PATIENT),
    )
    assert changed.json()["external_comparison"]["latest_attempt"]["outcome"] == "issues-found"
    issue = client.get(
        f"/api/runs/{created['id']}/issues", params={"phase": "external-comparison"}
    ).json()["items"][0]
    saved = client.patch(
        f"/api/issues/{issue['id']}",
        json={"resolution": "confirmed-defect", "note": "Export differs."},
    )
    assert saved.status_code == 200, saved.text

    again = _compare(
        client,
        created["id"],
        _patient_export({"patient_ref": "PAT-1", "given_name": "Changed"}),
        _mapping(PATIENT),
    )
    kept = client.get(f"/api/issues/{issue['id']}")
    assert kept.status_code == 200
    assert kept.json()["note"] == "Export differs."
    assert kept.json()["current"] is True
    assert again.json()["external_comparison"]["attempts"][-1]["outcome"] == "issues-found"

    duplicate = _csv(
        _patient_headers(),
        [
            {
                "patient_ref": "PAT-1",
                "family_name": "Northgate",
                "given_name": "Ada",
                "middle_name": "",
                "date_of_birth": "1984-03-02",
                "administrative_sex": "F",
                "postal_code": "SYN-100",
                "city": "Example City",
                "phone_number": "000-000-0000",
            },
            {
                "patient_ref": "PAT-1",
                "family_name": "Northgate",
                "given_name": "Bea",
                "middle_name": "",
                "date_of_birth": "1984-03-02",
                "administrative_sex": "F",
                "postal_code": "SYN-100",
                "city": "Example City",
                "phone_number": "000-000-0000",
            },
        ],
    )
    failed = _compare(client, created["id"], duplicate, _mapping(PATIENT))
    assert failed.status_code == 200, failed.text
    external = failed.json()["external_comparison"]
    assert external["latest_attempt"]["outcome"] == "verification-failed"
    assert external["latest_attempt"]["metrics"] is None
    assert "more than one record" in external["latest_attempt"]["summary"]
    assert external["last_completed"]["outcome"] == "issues-found"
    assert external["last_completed"]["metrics"]["changed"] == 1
    still = client.get(f"/api/issues/{issue['id']}").json()
    assert still["note"] == "Export differs."
    assert still["current"] is True

    malformed = _compare(client, created["id"], b'a,b\n"unterminated', _mapping(PATIENT))
    assert malformed.status_code == 422
    after_malformed = client.get(f"/api/runs/{created['id']}").json()["external_comparison"]
    assert len(after_malformed["attempts"]) == len(external["attempts"])
    assert after_malformed["last_completed"]["metrics"]["changed"] == 1

    incompatible = dict(_mapping(PATIENT))
    incompatible.pop("empty_is_null")
    rejected = _compare(
        client, created["id"], _patient_export({"patient_ref": "PAT-1"}), incompatible
    )
    assert rejected.status_code == 422
    assert "empty_is_null" in rejected.json()["detail"]
    untouched = client.get(f"/api/runs/{created['id']}").json()
    assert len(untouched["external_comparison"]["attempts"]) == len(external["attempts"])
    assert untouched["metrics"]["loaded"] == 1
    assert _fingerprint(created["id"])["snapshot"] is not None


def test_null_token_and_untrimmed_text_are_explicit(client: TestClient) -> None:
    created = _create(client, "external nulls", patient_csv(patient_row("PAT-1")))
    _migrate(client, created["id"])
    literal = _compare(
        client,
        created["id"],
        _patient_export({"patient_ref": "PAT-1", "middle_name": ""}),
        _mapping(PATIENT, empty_is_null=False),
    )
    assert literal.status_code == 200, literal.text
    assert literal.json()["external_comparison"]["latest_attempt"]["metrics"]["changed"] == 1

    token_file = _patient_export({"patient_ref": "PAT-1", "middle_name": "(null)"})
    matched = _compare(
        client,
        created["id"],
        token_file,
        _mapping(PATIENT, empty_is_null=False, null_token="(null)"),
    )
    assert matched.status_code == 200, matched.text
    assert matched.json()["external_comparison"]["latest_attempt"]["metrics"]["matching"] == 1

    spaced = _compare(
        client,
        created["id"],
        _patient_export({"patient_ref": "PAT-1", "given_name": "Ada "}),
        _mapping(PATIENT),
    )
    assert spaced.json()["external_comparison"]["latest_attempt"]["metrics"]["changed"] == 1
    issue = client.get(
        f"/api/runs/{created['id']}/issues", params={"phase": "external-comparison"}
    ).json()["items"][0]
    assert issue["found_value"] == "Ada "


def test_facility_export_matches_and_a_bad_date_fails_closed(client: TestClient) -> None:
    headers = list(FACILITY.source_field_names)
    source = _csv(
        headers,
        [
            {
                "facility_ref": "FAC-1",
                "facility_name": "North Clinic",
                "facility_type": "clinic",
                "city": "Example City",
                "postal_code": "SYN-100",
                "phone_number": "000-000-0000",
                "licensed_on": "2012-04-01",
            }
        ],
    )
    created = _create(client, "external facility", source, FACILITY.id)
    _migrate(client, created["id"])
    before = _fingerprint(created["id"])
    exact = _compare(client, created["id"], source, _mapping(FACILITY))
    assert exact.status_code == 200, exact.text
    assert exact.json()["external_comparison"]["latest_attempt"]["metrics"]["matching"] == 1
    assert exact.json()["external_comparison"]["latest_attempt"]["key_field"] == "facility_ref"

    bad_date = _csv(
        headers,
        [
            {
                "facility_ref": "FAC-1",
                "facility_name": "North Clinic",
                "facility_type": "clinic",
                "city": "Example City",
                "postal_code": "SYN-100",
                "phone_number": "000-000-0000",
                "licensed_on": "04/01/2012",
            }
        ],
    )
    failed = _compare(client, created["id"], bad_date, _mapping(FACILITY))
    assert failed.status_code == 200, failed.text
    external = failed.json()["external_comparison"]
    assert external["latest_attempt"]["outcome"] == "verification-failed"
    assert "licensed_on" in external["latest_attempt"]["summary"]
    assert external["last_completed"]["metrics"]["matching"] == 1
    assert _fingerprint(created["id"]) == before
    audit = client.get(f"/api/runs/{created['id']}/audit")
    assert audit.status_code == 200
    kinds = [item["event_type"] for item in audit.json()["items"]]
    assert "external_comparison_attempted" in kinds
    assert "verification_attempted" not in kinds


def test_external_comparison_refuses_a_fixture_and_a_run_that_has_not_migrated(
    client: TestClient,
) -> None:
    waiting = _create(client, "not migrated", patient_csv(patient_row("PAT-1")))
    early = _compare(
        client, waiting["id"], _patient_export({"patient_ref": "PAT-1"}), _mapping(PATIENT)
    )
    assert early.status_code == 409
    fixture = _compare(
        client, "run-1042", _patient_export({"patient_ref": "PAT-1"}), _mapping(PATIENT)
    )
    assert fixture.status_code == 409
    assert client.get("/api/runs/run-1042").json()["external_comparison"]["attempts"] == []


def test_preview_and_review_do_not_store_a_comparison(client: TestClient) -> None:
    created = _create(client, "external review", patient_csv(patient_row("PAT-1")))
    _migrate(client, created["id"])
    body = _patient_export({"patient_ref": "PAT-1"})
    preview = client.post(
        f"/api/runs/{created['id']}/external-comparison/preview",
        files={"source": ("export.csv", body, "text/csv")},
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["record_count"] == 1
    assert "patient_ref" in preview.json()["headers"]
    review = client.post(
        f"/api/runs/{created['id']}/external-comparison/review",
        data={"export_mapping": json.dumps(_mapping(PATIENT))},
        files={"source": ("export.csv", body, "text/csv")},
    )
    assert review.status_code == 200, review.text
    assert review.json()["accepted"] is True
    assert review.json()["mapping_hash"]
    stored = client.get(f"/api/runs/{created['id']}").json()
    assert stored["external_comparison"]["attempts"] == []


def test_header_only_export_reports_every_expected_record_missing(client: TestClient) -> None:
    created = _create(client, "header only export", patient_csv(patient_row("PAT-1")))
    migrated = _migrate(client, created["id"])
    before = _fingerprint(created["id"])
    header = _patient_export()
    preview = client.post(
        f"/api/runs/{created['id']}/external-comparison/preview",
        files={"source": ("export.csv", header, "text/csv")},
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["record_count"] == 0
    assert preview.json()["headers"][0] == "patient_ref"
    response = _compare(client, created["id"], header, _mapping(PATIENT))
    assert response.status_code == 200, response.text
    attempt = response.json()["external_comparison"]["latest_attempt"]
    assert attempt["outcome"] == "issues-found"
    assert attempt["metrics"]["expected_records"] == 1
    assert attempt["metrics"]["target_records_found"] == 0
    assert attempt["metrics"]["matching"] == 0
    assert attempt["metrics"]["missing"] == 1
    assert attempt["metrics"]["changed"] == 0
    assert attempt["metrics"]["unexpected"] == 0
    issues = client.get(
        f"/api/runs/{created['id']}/issues",
        params={"phase": "external-comparison"},
    ).json()["items"]
    assert len(issues) == 1
    assert issues[0]["finding"] == "missing"
    assert issues[0]["record_key"] == "PAT-1"
    assert response.json()["metrics"] == migrated["metrics"]
    assert response.json()["verification_status"] == "not-run"
    assert _fingerprint(created["id"]) == before

    empty = client.post(
        f"/api/runs/{created['id']}/external-comparison/preview",
        files={"source": ("export.csv", b"", "text/csv")},
    )
    assert empty.status_code == 422
    assert empty.json()["detail"] == "The source file is empty."


def test_header_only_and_empty_source_files_are_still_rejected(client: TestClient) -> None:
    header = client.post(
        "/api/runs",
        data={"name": "header only source", "profile_id": PATIENT.id},
        files=csv_upload(name="header-only.csv", body=_patient_export()),
    )
    assert header.status_code == 422
    assert "no records" in header.json()["detail"]
    empty = client.post(
        "/api/runs",
        data={"name": "empty source", "profile_id": PATIENT.id},
        files=csv_upload(name="empty.csv", body=b""),
    )
    assert empty.status_code == 422
    assert empty.json()["detail"] == "The source file is empty."
    discovery = client.post(
        "/api/source-discovery",
        files=csv_upload(name="header-only.csv", body=_patient_export()),
    )
    assert discovery.status_code == 422
    assert "no records" in discovery.json()["detail"]


def test_external_attempts_reject_update_and_delete(client: TestClient) -> None:
    created = _create(client, "append only attempts", patient_csv(patient_row("PAT-1")))
    _migrate(client, created["id"])
    first = _compare(
        client, created["id"], _patient_export({"patient_ref": "PAT-1"}), _mapping(PATIENT)
    )
    assert first.status_code == 200, first.text
    original = first.json()["external_comparison"]["attempts"][0]["summary"]
    with repository.transaction() as conn:
        updated = conn.execute(
            """
            UPDATE application.external_comparison_attempts
            SET summary = 'rewritten'
            WHERE run_id = %s
            """,
            (created["id"],),
        )
        deleted = conn.execute(
            "DELETE FROM application.external_comparison_attempts WHERE run_id = %s",
            (created["id"],),
        )
    assert updated.rowcount == 0
    assert deleted.rowcount == 0
    stored = client.get(f"/api/runs/{created['id']}").json()
    assert stored["external_comparison"]["attempts"][0]["summary"] == original
    second = _compare(
        client, created["id"], _patient_export({"patient_ref": "PAT-1"}), _mapping(PATIENT)
    )
    assert second.status_code == 200, second.text
    assert len(second.json()["external_comparison"]["attempts"]) == 2
