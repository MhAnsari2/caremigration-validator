"""Time create, migrate, and verify for deterministic synthetic extracts.

Run from the repository root with DATABASE_URL and TEST_DATABASE_URL set.
The script reuses the pytest database guard and points the process at the
isolated test database before it starts TestClient. It does not change
application code. It prints one JSON object per case and returns a nonzero
status when an expected outcome, status, count, or cap check fails.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "tests"))

from baseline.specify import expected_loaded_row, mixed_rows, render_csv, scale_rows  # noqa: E402

CAP_DETAIL = "The source file exceeds the 10000 row limit."


def _elapsed(started: float) -> float:
    return round(time.perf_counter() - started, 3)


def scale_failures(
    size: int, observed: dict, *, expected_readiness: int = 0, expected_transformed: int = 0
) -> list[str]:
    """Reasons one measured size missed the handwritten expectation."""
    reasons: list[str] = []
    if observed.get("create_status") != 201:
        reasons.append(f"create status {observed.get('create_status')}")
        return reasons
    if observed.get("migrate_status") != 200:
        reasons.append(f"migrate status {observed.get('migrate_status')}")
    if observed.get("verify_status") != 200:
        reasons.append(f"verify status {observed.get('verify_status')}")
    if observed.get("status") != "migrated":
        reasons.append(f"status {observed.get('status')}")
    if observed.get("verification_status") != "passed":
        reasons.append(f"verification status {observed.get('verification_status')}")
    metrics = observed.get("metrics") or {}
    read = metrics.get("records_read")
    readiness = metrics.get("readiness_rejected")
    transformed = metrics.get("transformation_rejected")
    blocked = metrics.get("blocked_at_load")
    loaded = metrics.get("loaded")
    if read != size:
        reasons.append(f"records read {read}")
    expected_loaded = size - expected_readiness - expected_transformed
    if readiness != expected_readiness:
        reasons.append(f"readiness rejected {readiness}")
    if transformed != expected_transformed:
        reasons.append(f"transformation rejected {transformed}")
    if blocked != 0:
        reasons.append(f"blocked at load {blocked}")
    if loaded != expected_loaded:
        reasons.append(f"loaded {loaded}")
    if None not in (read, readiness, transformed, blocked, loaded):
        if read != readiness + transformed + blocked + loaded:
            reasons.append("count invariant failed")
    elif "count invariant failed" not in reasons:
        reasons.append("count invariant failed")
    if observed.get("matching") != expected_loaded:
        reasons.append(f"matching {observed.get('matching')}")
    if observed.get("destination_matches_independent_expectation") is not True:
        reasons.append("destination differed from the independent expectation")
    return reasons


def cap_failures(status_code: int, detail: object) -> list[str]:
    """Reasons the over-cap upload was not refused as specified."""
    reasons: list[str] = []
    if status_code != 422:
        reasons.append(f"create status {status_code}")
    if detail != CAP_DETAIL:
        reasons.append(f"detail {detail!r}")
    return reasons


def _destination_rows(run_id: str) -> list[dict]:
    from app.repository import repository

    with repository.transaction() as conn:
        stored = conn.execute(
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
    return [dict(row) for row in stored]


def main() -> int:
    from db_guard import assert_safe_test_database, configure_test_environment

    try:
        configure_test_environment()
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    from fastapi.testclient import TestClient

    from app.fixtures import PATIENT_PROFILE
    from app.main import app

    try:
        assert_safe_test_database()
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    failures: list[str] = []
    with TestClient(app) as client:
        samples = ROOT / "frontend" / "public" / "demonstrations"
        for size, filename in (
            (100, "scale-100.csv"),
            (1_000, "scale-1000.csv"),
            (1_000, "patients-1000-mixed.csv"),
            (5_000, "scale-5000.csv"),
            (10_000, "patients-10000-valid.csv"),
        ):
            mixed = filename == "patients-1000-mixed.csv"
            rows = mixed_rows() if mixed else scale_rows(size)
            expected = [
                expected_loaded_row(row) for i, row in enumerate(rows)
                if not mixed or i % 200 >= 4
            ]
            payload = render_csv(rows)
            if filename.startswith("patients-"):
                published = (samples / filename).read_bytes()
                if published.replace(b"\r\n", b"\n") != payload:
                    raise ValueError(f"{filename} differs from the synthetic specification")
                payload = published
            exclusions = {"expected_readiness": 10, "expected_transformed": 10} if mixed else {}
            started = time.perf_counter()
            created = client.post(
                "/api/runs",
                data={"name": filename, "profile_id": PATIENT_PROFILE.id},
                files={"source": (filename, payload, "text/csv")},
            )
            create_s = _elapsed(started)
            observed: dict = {
                "rows": size,
                "file": filename,
                "bytes": len(payload),
                "create_seconds": create_s,
                "create_status": created.status_code,
            }
            if created.status_code != 201:
                observed["error"] = created.text
                print(json.dumps(observed))
                failures.extend(
                    f"{filename}: {reason}" for reason in scale_failures(size, observed, **exclusions)
                )
                continue
            run_id = created.json()["id"]
            started = time.perf_counter()
            migrated = client.post(f"/api/runs/{run_id}/migrate")
            migrate_s = _elapsed(started)
            started = time.perf_counter()
            verified = client.post(f"/api/runs/{run_id}/verify")
            verify_s = _elapsed(started)
            body = verified.json() if verified.headers.get("content-type", "").startswith("application/json") else {}
            metrics = body.get("metrics") or {}
            actual = _destination_rows(run_id)
            observed.update(
                {
                    "migrate_seconds": migrate_s,
                    "verify_seconds": verify_s,
                    "status": body.get("status"),
                    "verification_status": body.get("verification_status"),
                    "loaded": metrics.get("loaded"),
                    "matching": (body.get("verification") or {}).get("matching"),
                    "invariant": (
                        metrics.get("records_read")
                        == (metrics.get("readiness_rejected") or 0)
                        + (metrics.get("transformation_rejected") or 0)
                        + (metrics.get("blocked_at_load") or 0)
                        + (metrics.get("loaded") or 0)
                        if metrics
                        else False
                    ),
                    "destination_matches_independent_expectation": actual == expected,
                    "migrate_status": migrated.status_code,
                    "verify_status": verified.status_code,
                    "metrics": metrics,
                }
            )
            print(json.dumps(observed))
            failures.extend(f"{filename}: {reason}" for reason in scale_failures(size, observed, **exclusions))

        extra = scale_rows(10_001)
        refused = client.post(
            "/api/runs",
            data={"name": "Stage 14 over cap", "profile_id": PATIENT_PROFILE.id},
            files={"source": ("over-cap.csv", render_csv(extra), "text/csv")},
        )
        detail = refused.json().get("detail") if refused.headers.get("content-type", "").startswith("application/json") else None
        print(json.dumps({"rows": 10_001, "create_status": refused.status_code, "detail": detail}))
        failures.extend(f"10001: {reason}" for reason in cap_failures(refused.status_code, detail))

    if failures:
        print("Expected outcome checks failed:", file=sys.stderr)
        for reason in failures:
            print(reason, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
