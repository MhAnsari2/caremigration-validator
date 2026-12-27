"""Render stored run and issue rows as CSV.

This module does not read the database, call HTTP, or recompute migration
or verification. The caller supplies the rows it already stored.

A missing value is an empty field. A stored empty string is also an empty
field. Verification already stores a null target value as the text ``(null)``,
and that text is written unchanged.

A cell is prefixed with an apostrophe when a spreadsheet would treat it as a
formula. That includes a value that starts with ``=``, ``+``, ``-``, ``@``, a
tab, a carriage return, or a line feed, and the full-width markers ``＝``,
``＋``, ``－``, and ``＠``. The same markers are escaped when spaces, tabs, or
line breaks hide them at the start of the cell. The characters after the
apostrophe are the original text, so a multiline note that starts with
ordinary text keeps its line breaks. This module does not change the stored
value.
"""

import csv
import io
from collections.abc import Sequence

from app.models import (
    ExternalComparisonIssue,
    LoadingIssue,
    MigrationIssue,
    ReadinessIssue,
    Run,
    TransformationIssue,
    VerificationIssue,
)

COLUMNS = (
    "run_id",
    "run_name",
    "run_status",
    "created_at",
    "source_file_name",
    "profile_id",
    "profile_version",
    "engine_version",
    "records_read",
    "readiness_rejected",
    "transformation_rejected",
    "blocked_at_load",
    "loaded",
    "verification_status",
    "issue_id",
    "phase",
    "record_key",
    "check_id",
    "check_name",
    "field",
    "severity",
    "resolution",
    "note",
    "explanation",
    "source_value",
    "output_constraint",
    "database_constraint",
    "attempted_value",
    "finding",
    "expected_value",
    "found_value",
    "finding_state",
)

# A leading apostrophe makes the cell text. Tab, carriage return, and line
# feed are included because a spreadsheet can treat the following character
# as the start of the cell. Full-width markers are the forms a spreadsheet
# can fold back to =, +, -, and @.
_IMMEDIATE_PREFIXES = frozenset("=+-@\t\r\n＝＋－＠")
_FORMULA_MARKERS = frozenset("=+-@＝＋－＠")
# Skipped only to see whether a formula marker follows. The original
# characters stay in the exported cell.
_LEADING_WHITESPACE = " \t\r\n\v\f\u00a0\u3000"


def render_issues_csv(run: Run, issues: Sequence[MigrationIssue]) -> bytes:
    """Return a UTF-8 CSV, including the header when there are no issues."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(COLUMNS)
    for issue in issues:
        writer.writerow(_row(run, issue))
    return buffer.getvalue().encode("utf-8-sig")


def _row(run: Run, issue: MigrationIssue) -> list[str]:
    source_value = None
    output_constraint = None
    database_constraint = None
    attempted_value = None
    finding = None
    expected_value = None
    found_value = None
    finding_state = None
    if isinstance(issue, ReadinessIssue):
        source_value = issue.source_value
    elif isinstance(issue, TransformationIssue):
        source_value = issue.source_value
        output_constraint = issue.output_constraint
    elif isinstance(issue, LoadingIssue):
        database_constraint = issue.database_constraint
        attempted_value = issue.attempted_value
    elif isinstance(issue, (VerificationIssue, ExternalComparisonIssue)):
        finding = issue.finding.value
        expected_value = issue.expected_value
        found_value = issue.found_value
        finding_state = "current" if issue.current else "historical"
    return [
        _cell(run.id),
        _cell(run.name),
        _cell(run.status.value),
        _cell(run.created_at),
        _cell(run.source_file_name),
        _cell(run.profile_id),
        _cell(run.profile_version),
        _cell(run.engine_version),
        _cell(run.metrics.records_read),
        _cell(run.metrics.readiness_rejected),
        _cell(run.metrics.transformation_rejected),
        _cell(run.metrics.blocked_at_load),
        _cell(run.metrics.loaded),
        _cell(run.verification_status.value),
        _cell(issue.id),
        _cell(issue.phase.value),
        _cell(issue.record_key),
        _cell(issue.check_id),
        _cell(issue.check_name),
        _cell(issue.field),
        _cell(issue.severity.value),
        _cell(issue.resolution.value),
        _cell(issue.note),
        _cell(issue.explanation),
        _cell(source_value),
        _cell(output_constraint),
        _cell(database_constraint),
        _cell(attempted_value),
        _cell(finding),
        _cell(expected_value),
        _cell(found_value),
        _cell(finding_state),
    ]


def _cell(value: str | int | None) -> str:
    if value is None:
        return ""
    text = str(value)
    if _formula_carrier(text):
        return "'" + text
    return text


def _formula_carrier(text: str) -> bool:
    if not text:
        return False
    if text[0] in _IMMEDIATE_PREFIXES:
        return True
    remainder = text.lstrip(_LEADING_WHITESPACE)
    return bool(remainder) and remainder[0] in _FORMULA_MARKERS
