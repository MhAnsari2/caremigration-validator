"""CSV formatting for stored issues. No database and no API."""

import csv
import io

from app.export_format import COLUMNS, render_issues_csv
from app.models import (
    ExternalComparisonIssue,
    LoadingIssue,
    MigrationMetrics,
    ReadinessIssue,
    ResolutionStatus,
    Run,
    RunStatus,
    Severity,
    TransformationIssue,
    VerificationFinding,
    VerificationIssue,
    VerificationStatus,
)

_FORMULA_VALUES = ("=1+1", "+1", "-1", "@SUM(A1)", "\t=1", "\r=1")


def test_empty_export_is_a_header_row() -> None:
    payload = render_issues_csv(_run(), [])
    rows = _parse(payload)
    assert rows == [list(COLUMNS)]
    assert payload.startswith(b"\xef\xbb\xbf")


def test_export_preserves_values_for_every_phase() -> None:
    issues = (
        ReadinessIssue(
            id="iss-r",
            run_id="run-1",
            phase="readiness",
            record_key="PAT-1",
            check_id="RDY-REQ-01",
            check_name="Required source value is missing",
            explanation="family_name is empty.",
            severity=Severity.HIGH,
            resolution=ResolutionStatus.UNREVIEWED,
            note="",
            field="family_name",
            source_value="",
        ),
        TransformationIssue(
            id="iss-t",
            run_id="run-1",
            phase="transformation",
            record_key="PAT-2",
            check_id="TRN-MAP-01",
            check_name="Value could not be mapped",
            explanation="X is not a mapped sex code.",
            severity=Severity.HIGH,
            resolution=ResolutionStatus.ACCEPTED,
            note="Leave X unchanged.",
            field="administrative_sex",
            source_value="X",
            output_constraint="administrative_sex IN ('F', 'M', 'U')",
        ),
        LoadingIssue(
            id="iss-l",
            run_id="run-1",
            phase="loading",
            record_key="PAT-3",
            check_id="LOD-UK-01",
            check_name="Target unique constraint refused the record",
            explanation="The database refused the row.",
            severity=Severity.HIGH,
            resolution=ResolutionStatus.UNREVIEWED,
            note="",
            field="patient_ref",
            database_constraint="UNIQUE (patient_ref)",
            attempted_value="PAT-3",
        ),
        VerificationIssue(
            id="iss-current",
            run_id="run-1",
            phase="verification",
            record_key="PAT-4",
            check_id="VFY-CHG-01",
            check_name="A loaded value does not match what was expected",
            explanation="family_name differs.",
            severity=Severity.HIGH,
            resolution=ResolutionStatus.UNREVIEWED,
            note="",
            field="family_name",
            finding=VerificationFinding.CHANGED,
            expected_value="(null)",
            found_value="Ng",
            current=True,
        ),
        VerificationIssue(
            id="iss-history",
            run_id="run-1",
            phase="verification",
            record_key="PAT-5",
            check_id="VFY-MISS-01",
            check_name="Expected record is missing from the target",
            explanation="No longer reported.",
            severity=Severity.HIGH,
            resolution=ResolutionStatus.CONFIRMED_DEFECT,
            note="Kept on purpose.",
            field="patient_ref",
            finding=VerificationFinding.MISSING,
            expected_value="PAT-5",
            found_value="(absent)",
            current=False,
        ),
        ExternalComparisonIssue(
            id="iss-export",
            run_id="run-1",
            phase="external-comparison",
            record_key="PAT-9",
            check_id="VFY-UNX-01",
            check_name="Unexpected record found in the target",
            explanation="The exported file includes PAT-9.",
            severity=Severity.MEDIUM,
            resolution=ResolutionStatus.UNREVIEWED,
            note="",
            field="patient_ref",
            finding=VerificationFinding.UNEXPECTED,
            expected_value="(absent)",
            found_value="PAT-9",
            current=True,
        ),
    )
    by_id = {row[COLUMNS.index("issue_id")]: row for row in _parse(render_issues_csv(_run(), issues))[1:]}
    assert set(by_id) == {"iss-r", "iss-t", "iss-l", "iss-current", "iss-history", "iss-export"}

    readiness = by_id["iss-r"]
    assert readiness[COLUMNS.index("source_value")] == ""
    assert readiness[COLUMNS.index("expected_value")] == ""
    assert readiness[COLUMNS.index("finding_state")] == ""
    assert readiness[COLUMNS.index("source_file_name")] == ""
    assert "None" not in readiness

    transformed = by_id["iss-t"]
    assert transformed[COLUMNS.index("source_value")] == "X"
    assert transformed[COLUMNS.index("output_constraint")] == "administrative_sex IN ('F', 'M', 'U')"
    assert transformed[COLUMNS.index("resolution")] == "accepted"
    assert transformed[COLUMNS.index("note")] == "Leave X unchanged."

    loading = by_id["iss-l"]
    assert loading[COLUMNS.index("database_constraint")] == "UNIQUE (patient_ref)"
    assert loading[COLUMNS.index("attempted_value")] == "PAT-3"
    assert loading[COLUMNS.index("source_value")] == ""

    current = by_id["iss-current"]
    assert current[COLUMNS.index("finding")] == "changed"
    assert current[COLUMNS.index("expected_value")] == "(null)"
    assert current[COLUMNS.index("found_value")] == "Ng"
    assert current[COLUMNS.index("finding_state")] == "current"

    historical = by_id["iss-history"]
    assert historical[COLUMNS.index("finding_state")] == "historical"
    exported = by_id["iss-export"]
    assert exported[COLUMNS.index("phase")] == "external-comparison"
    assert exported[COLUMNS.index("finding")] == "unexpected"
    assert exported[COLUMNS.index("expected_value")] == "(absent)"
    assert exported[COLUMNS.index("found_value")] == "PAT-9"
    assert exported[COLUMNS.index("finding_state")] == "current"
    assert historical[COLUMNS.index("found_value")] == "(absent)"
    assert historical[COLUMNS.index("note")] == "Kept on purpose."
    assert historical[COLUMNS.index("records_read")] == "2"
    assert historical[COLUMNS.index("loaded")] == "1"
    assert historical[COLUMNS.index("profile_version")] == "v1"
    assert historical[COLUMNS.index("engine_version")] == "0.1.0"


def test_export_quotes_commas_quotes_unicode_and_newlines() -> None:
    note = 'Line 1, "quoted"\n佐藤\r\ncafé'
    issue = ReadinessIssue(
        id="iss-text",
        run_id="run-1",
        phase="readiness",
        record_key="PAT,1",
        check_id="RDY-REQ-01",
        check_name='Check "name"',
        explanation=note,
        severity=Severity.HIGH,
        resolution=ResolutionStatus.UNREVIEWED,
        note=note,
        field="family_name",
        source_value="佐藤, café",
    )
    run = _run(name='Rehearsal, "north"')
    row = _parse(render_issues_csv(run, [issue]))[1]
    assert row[COLUMNS.index("run_name")] == 'Rehearsal, "north"'
    assert row[COLUMNS.index("record_key")] == "PAT,1"
    assert row[COLUMNS.index("note")] == note
    assert row[COLUMNS.index("source_value")] == "佐藤, café"
    assert row[COLUMNS.index("explanation")] == note


def test_export_prefixes_hidden_and_fullwidth_formulas() -> None:
    hidden = (
        "\n=1+1",
        "\n+1",
        "\r\n-1",
        " =1+1",
        "\t=1+1",
        "  @SUM(A1)",
        " \n =1+1",
        "\u00a0=1+1",
        "＝1+1",
        "＋1",
        "－1",
        "＠SUM(A1)",
        " ＝1+1",
        "\n＝1+1",
    )
    for dangerous in hidden:
        issue = ReadinessIssue(
            id="iss-formula",
            run_id="run-1",
            phase="readiness",
            record_key="PAT-1",
            check_id="RDY-FMT-01",
            check_name="Source date is not a valid calendar date",
            explanation="The date is not a calendar date.",
            severity=Severity.HIGH,
            resolution=ResolutionStatus.UNREVIEWED,
            note=dangerous,
            field="date_of_birth",
            source_value=dangerous,
        )
        row = _parse(render_issues_csv(_run(), [issue]))[1]
        assert row[COLUMNS.index("source_value")] == f"'{dangerous}"
        assert row[COLUMNS.index("note")] == f"'{dangerous}"

    multiline = 'Reviewed with the source team.\nStill open.\r\nExpected = stored.'
    safe = ReadinessIssue(
        id="iss-multiline",
        run_id="run-1",
        phase="readiness",
        record_key="PAT-1",
        check_id="RDY-REQ-01",
        check_name="Required",
        explanation=multiline,
        severity=Severity.HIGH,
        resolution=ResolutionStatus.UNREVIEWED,
        note=multiline,
        field="family_name",
        source_value="Northgate",
    )
    row = _parse(render_issues_csv(_run(), [safe]))[1]
    assert row[COLUMNS.index("note")] == multiline
    assert row[COLUMNS.index("explanation")] == multiline
    assert row[COLUMNS.index("source_value")] == "Northgate"


def test_export_prefixes_spreadsheet_formulas() -> None:
    for dangerous in _FORMULA_VALUES:
        issue = ReadinessIssue(
            id="iss-formula",
            run_id="run-1",
            phase="readiness",
            record_key="PAT-1",
            check_id="RDY-FMT-01",
            check_name="Source date is not a valid calendar date",
            explanation="The date is not a calendar date.",
            severity=Severity.HIGH,
            resolution=ResolutionStatus.UNREVIEWED,
            note=dangerous,
            field="date_of_birth",
            source_value=dangerous,
        )
        row = _parse(render_issues_csv(_run(), [issue]))[1]
        assert row[COLUMNS.index("source_value")] == f"'{dangerous}"
        assert row[COLUMNS.index("note")] == f"'{dangerous}"
    safe = ReadinessIssue(
        id="iss-safe",
        run_id="run-1",
        phase="readiness",
        record_key="PAT-1",
        check_id="RDY-REQ-01",
        check_name="Required",
        explanation="A middle equals sign = is text.",
        severity=Severity.HIGH,
        resolution=ResolutionStatus.UNREVIEWED,
        note="1+1",
        field="family_name",
        source_value="Northgate",
    )
    row = _parse(render_issues_csv(_run(source_file_name="legacy.csv"), [safe]))[1]
    assert row[COLUMNS.index("source_value")] == "Northgate"
    assert row[COLUMNS.index("note")] == "1+1"
    assert row[COLUMNS.index("explanation")] == "A middle equals sign = is text."
    assert row[COLUMNS.index("source_file_name")] == "legacy.csv"


def _run(**overrides: object) -> Run:
    payload: dict[str, object] = {
        "id": "run-1",
        "name": "Rehearsal",
        "status": RunStatus.MIGRATED,
        "created_at": "2026-12-03T15:04:05Z",
        "source_file_name": None,
        "profile_id": "profile-patient-v1",
        "profile_version": "v1",
        "engine_version": "0.1.0",
        "metrics": MigrationMetrics(
            records_read=2,
            readiness_rejected=1,
            transformation_rejected=0,
            blocked_at_load=0,
            loaded=1,
        ),
        "verification_status": VerificationStatus.ISSUES_FOUND,
        "verification_available": True,
        "verification_mode": "independent",
    }
    payload.update(overrides)
    return Run(**payload)  # type: ignore[arg-type]


def _parse(payload: bytes) -> list[list[str]]:
    text = payload.decode("utf-8-sig")
    return list(csv.reader(io.StringIO(text)))
