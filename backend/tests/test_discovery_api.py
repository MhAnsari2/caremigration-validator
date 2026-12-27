"""Source discovery over HTTP. A preview does not store a run."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.discovery import MAX_DISCOVERY_COLUMNS
from app.fixtures import PATIENT_PROFILE
from app.profiles import patient_profile

DEMONSTRATIONS = (
    Path(__file__).resolve().parents[2] / "frontend" / "public" / "demonstrations"
)


def _runs(client: TestClient) -> int:
    response = client.get("/api/runs")
    assert response.status_code == 200
    return response.json()["total"]


def test_profile_publishes_the_source_contract() -> None:
    assert list(PATIENT_PROFILE.source_fields) == list(patient_profile().source_field_names)


def test_unfamiliar_csv_is_previewed_and_stores_no_run(client: TestClient) -> None:
    before = _runs(client)
    response = client.post(
        "/api/source-discovery",
        files={
            "source": (
                "clinic-extract.csv",
                "mrn,last,first\nA-1,Ng,Mina\nA-2,Okoye,Sam\n",
                "text/csv",
            )
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["headers"] == ["mrn", "last", "first"]
    assert body["original_headers"] == ["mrn", "last", "first"]
    assert body["columns"][0]["original_name"] == "mrn"
    assert body["record_count"] == 2
    assert body["sample_rows"][0]["record_number"] == 1
    assert body["sample_rows"][0]["source_line"] == 2
    assert body["sample_rows"][0]["values"] == ["A-1", "Ng", "Mina"]
    assert body["columns"][0]["observed_type"] == "text"
    assert "Not a confirmed field type" in body["columns"][0]["suggestion"]
    assert "id" not in body
    assert _runs(client) == before

    refused = client.post(
        "/api/runs",
        data={"name": "Unfamiliar extract", "profile_id": PATIENT_PROFILE.id},
        files={
            "source": (
                "clinic-extract.csv",
                b"mrn,last,first\nA-1,Ng,Mina\n",
                "text/csv",
            )
        },
    )
    assert refused.status_code == 422
    assert "missing" in refused.json()["detail"]
    assert _runs(client) == before


def test_original_headers_and_the_column_cap(client: TestClient) -> None:
    before = _runs(client)
    spaced = client.post(
        "/api/source-discovery",
        files={"source": ("spaced.csv", b" MRN ,last\nA-1,Ng\n", "text/csv")},
    )
    assert spaced.status_code == 200, spaced.text
    body = spaced.json()
    assert body["headers"] == ["MRN", "last"]
    assert body["original_headers"] == [" MRN ", "last"]
    assert body["columns"][0]["name"] == "MRN"
    assert body["columns"][0]["original_name"] == " MRN "
    assert _runs(client) == before

    names = [f"c{index}" for index in range(MAX_DISCOVERY_COLUMNS + 1)]
    wide = (",".join(names) + "\n" + ",".join("1" for _ in names) + "\n").encode("utf-8")
    rejected = client.post(
        "/api/source-discovery",
        files={"source": ("wide.csv", wide, "text/csv")},
    )
    assert rejected.status_code == 422
    assert f"{MAX_DISCOVERY_COLUMNS} columns" in rejected.json()["detail"]
    assert _runs(client) == before


def test_malformed_discovery_is_422_and_stores_no_run(client: TestClient) -> None:
    before = _runs(client)
    response = client.post(
        "/api/source-discovery",
        files={"source": ("bad.csv", b'code\n"unterminated\n', "text/csv")},
    )
    assert response.status_code == 422
    assert "not valid CSV" in response.json()["detail"]
    assert _runs(client) == before

    wrong_type = client.post(
        "/api/source-discovery",
        files={"source": ("notes.txt", b"code\nA\n", "text/plain")},
    )
    assert wrong_type.status_code == 422
    assert wrong_type.json()["detail"] == "The source file must be a CSV."
    assert _runs(client) == before


def test_sample_file_can_be_discovered_and_still_checked(client: TestClient) -> None:
    payload = (DEMONSTRATIONS / "successful-migration.csv").read_bytes()
    before = _runs(client)
    preview = client.post(
        "/api/source-discovery",
        files={"source": ("successful-migration.csv", payload, "text/csv")},
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["headers"] == list(PATIENT_PROFILE.source_fields)
    assert body["original_headers"] == body["headers"]
    assert body["sample_rows"][0]["values"][2] == " Mina "
    assert _runs(client) == before

    created = client.post(
        "/api/runs",
        data={"name": "Discovery sample", "profile_id": PATIENT_PROFILE.id},
        files={"source": ("successful-migration.csv", payload, "text/csv")},
    )
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "ready-to-migrate"
    assert _runs(client) == before + 1
