"""Exit-check rules for the Stage 14 scale script. No database and no API."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from baseline.measure_scale import CAP_DETAIL, cap_failures, scale_failures


def _ok(size: int) -> dict:
    return {
        "create_status": 201,
        "migrate_status": 200,
        "verify_status": 200,
        "status": "migrated",
        "verification_status": "passed",
        "matching": size,
        "destination_matches_independent_expectation": True,
        "metrics": {
            "records_read": size,
            "readiness_rejected": 0,
            "transformation_rejected": 0,
            "blocked_at_load": 0,
            "loaded": size,
        },
    }


def test_a_matching_scale_run_has_no_failures():
    assert scale_failures(100, _ok(100)) == []


def test_status_count_and_expectation_misses_are_reported():
    observed = _ok(100)
    observed["verify_status"] = 500
    observed["verification_status"] = "verification-failed"
    observed["matching"] = 0
    observed["destination_matches_independent_expectation"] = False
    observed["metrics"]["loaded"] = 99
    reasons = scale_failures(100, observed)
    assert "verify status 500" in reasons
    assert "verification status verification-failed" in reasons
    assert "loaded 99" in reasons
    assert "count invariant failed" in reasons
    assert "matching 0" in reasons
    assert "destination differed from the independent expectation" in reasons


def test_a_refused_create_does_not_invent_later_counts():
    assert scale_failures(100, {"create_status": 422}) == ["create status 422"]


def test_the_over_cap_upload_must_be_refused_with_the_row_limit():
    assert cap_failures(422, CAP_DETAIL) == []
    assert cap_failures(201, CAP_DETAIL) == ["create status 201"]
    assert "detail" in cap_failures(422, "stored a run")[0]
