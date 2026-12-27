"""Compare expectation records with destination records.

This module has no database, HTTP, or transformation imports. The caller
supplies both sides. A PostgreSQL reader and a future exported-CSV reader can
both produce the destination side without changing this comparison.

Records match on the business key. Matching, missing, unexpected, and changed
are record counts. A changed record contributes one field issue per value that
differs, and those field issues are not added to the changed count.

Null matches null and is shown as ``(null)``. A field or record that is not
present on one side is ``(absent)``. Values are compared exactly. Dates are
already ``YYYY-MM-DD`` text when they reach this module.

Re-verification keeps a current finding when the business key, finding, and
field match. That row keeps its id, resolution, and note. Expected value,
found value, and explanation are refreshed, and a second row is not inserted.

A previous finding the latest comparison does not report is removed when it
is still unreviewed and the note is empty. If a resolution other than
unreviewed was recorded, or the note is not empty, the row is kept and its
explanation states that the latest verification no longer reports it. That
retained row is not a current missing, unexpected, or changed record. If the
same discrepancy is reported again, the kept row becomes current and the
resolution and note stay.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

FindingKind = Literal["missing", "unexpected", "changed"]

ABSENT = "(absent)"
NULL_VALUE = "(null)"
OBSOLETE_FINDING_SENTENCE = (
    "The latest verification no longer reports this discrepancy. "
    "The recorded resolution and note were kept."
)
EXTERNAL_OBSOLETE_FINDING_SENTENCE = (
    "The latest external comparison no longer reports this discrepancy. "
    "The recorded resolution and note were kept."
)

_MISSING = object()
_FINDING_RANK = {"missing": 0, "changed": 1, "unexpected": 2}

CHECK_IDS = {
    "missing": "VFY-MISS-01",
    "unexpected": "VFY-UNX-01",
    "changed": "VFY-CHG-01",
}
CHECK_NAMES = {
    "missing": "Expected record is missing from the target",
    "unexpected": "Unexpected record found in the target",
    "changed": "A loaded value does not match what was expected",
}
SEVERITY = {"missing": "high", "unexpected": "medium", "changed": "high"}


class ComparisonError(Exception):
    """The two sides cannot be matched. No findings were produced."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class ComparedRecord:
    values: tuple[tuple[str, str | None], ...]


@dataclass(frozen=True)
class ComparisonIssue:
    record_key: str
    finding: FindingKind
    field: str
    expected_value: str
    found_value: str
    check_id: str
    check_name: str
    explanation: str
    severity: str


@dataclass(frozen=True)
class ComparisonResult:
    expected_records: int
    target_records_found: int
    matching: int
    missing: int
    unexpected: int
    changed: int
    issues: tuple[ComparisonIssue, ...]


@dataclass(frozen=True)
class StoredVerificationFinding:
    id: str
    record_key: str
    finding: str
    field: str
    resolution: str
    note: str
    explanation: str
    expected_value: str
    found_value: str
    check_id: str
    check_name: str
    severity: str


@dataclass(frozen=True)
class FindingWrite:
    """One verification issue to insert or refresh.

    ``id`` is None when the finding is new. Resolution and note are copied
    from the stored issue when the finding is already known.
    """

    id: str | None
    record_key: str
    finding: str
    field: str
    expected_value: str
    found_value: str
    check_id: str
    check_name: str
    explanation: str
    severity: str
    resolution: str
    note: str
    obsolete: bool


@dataclass(frozen=True)
class Reconciliation:
    writes: tuple[FindingWrite, ...]
    delete_ids: tuple[str, ...]


def compare_records(
    expected: Sequence[ComparedRecord],
    actual: Sequence[ComparedRecord],
    *,
    key_field: str,
    actual_label: str = "destination",
    read_phrase: str = "this run's destination",
    record_phrase: str = "destination record",
) -> ComparisonResult:
    """Return record counts and one issue per missing, unexpected, or changed field.

    The default phrases describe an internal destination read. An exported-file
    comparison can name that file instead. The matching rules do not change.
    """
    if key_field == "":
        raise ComparisonError(
            "Verification could not match records because the business key is "
            "not named. No verification issues were produced."
        )
    expected_by_key = _index(expected, key_field, "expectation snapshot")
    actual_by_key = _index(actual, key_field, actual_label)
    matching = 0
    missing = 0
    changed = 0
    unexpected = 0
    ordered: list[tuple[str, int, int, ComparisonIssue]] = []
    sequence = 0

    def add(issue: ComparisonIssue) -> None:
        nonlocal sequence
        ordered.append((issue.record_key, _FINDING_RANK[issue.finding], sequence, issue))
        sequence += 1

    for key in sorted(expected_by_key):
        expected_record = expected_by_key[key]
        actual_record = actual_by_key.get(key)
        if actual_record is None:
            missing += 1
            add(_missing_issue(key, expected_record, key_field, read_phrase))
            continue
        differences = _field_differences(expected_record, actual_record)
        if not differences:
            matching += 1
            continue
        changed += 1
        for field, expected_value, found_value in differences:
            add(_changed_issue(key, field, expected_value, found_value, record_phrase))

    for key in sorted(actual_by_key):
        if key in expected_by_key:
            continue
        unexpected += 1
        add(_unexpected_issue(key, actual_by_key[key], key_field, read_phrase))

    issues = tuple(item[3] for item in sorted(ordered))
    if matching + missing + changed != len(expected):
        raise ComparisonError(
            "Verification could not account for every expected record. "
            "No verification issues were produced."
        )
    if matching + unexpected + changed != len(actual):
        raise ComparisonError(
            "Verification could not account for every destination record. "
            "No verification issues were produced."
        )
    return ComparisonResult(
        expected_records=len(expected),
        target_records_found=len(actual),
        matching=matching,
        missing=missing,
        unexpected=unexpected,
        changed=changed,
        issues=issues,
    )


def reconcile_findings(
    stored: Sequence[StoredVerificationFinding],
    current: Sequence[ComparisonIssue],
    *,
    obsolete_sentence: str = OBSOLETE_FINDING_SENTENCE,
) -> Reconciliation:
    """Match the latest comparison to stored verification issues.

    Current findings keep a stored row when the business key, finding, and
    field match. Other stored rows are deleted, or retained when an analyst
    has recorded a resolution or a note.
    """
    current_by_identity: dict[tuple[str, str, str], ComparisonIssue] = {}
    for issue in current:
        identity = (issue.record_key, issue.finding, issue.field)
        if identity in current_by_identity:
            raise ComparisonError(
                "Verification produced two findings for the same record, "
                "finding, and field. No verification issues were produced."
            )
        current_by_identity[identity] = issue

    stored_by_identity: dict[tuple[str, str, str], StoredVerificationFinding] = {}
    duplicate_stored: list[StoredVerificationFinding] = []
    for item in sorted(stored, key=lambda finding: finding.id):
        identity = (item.record_key, item.finding, item.field)
        if identity in stored_by_identity:
            duplicate_stored.append(item)
            continue
        stored_by_identity[identity] = item

    writes: list[FindingWrite] = []
    delete_ids: list[str] = []
    used: set[tuple[str, str, str]] = set()
    for issue in current:
        identity = (issue.record_key, issue.finding, issue.field)
        existing = stored_by_identity.get(identity)
        if existing is None:
            writes.append(_write_from_issue(issue, stored_id=None))
        else:
            writes.append(_write_from_issue(issue, stored_id=existing.id, stored=existing))
            used.add(identity)

    for identity, item in stored_by_identity.items():
        if identity in used:
            continue
        _retire(item, writes, delete_ids, obsolete_sentence)
    for item in duplicate_stored:
        _retire(item, writes, delete_ids, obsolete_sentence)

    return Reconciliation(writes=tuple(writes), delete_ids=tuple(delete_ids))


def display_value(value: str | None) -> str:
    if value is None:
        return NULL_VALUE
    return value


def _index(
    records: Sequence[ComparedRecord], key_field: str, label: str
) -> dict[str, ComparedRecord]:
    indexed: dict[str, ComparedRecord] = {}
    for record in records:
        key = _business_key(record, key_field, label)
        if key in indexed:
            raise ComparisonError(
                f"Verification could not match records because the {label} "
                f"contains more than one record for {key}. "
                "No verification issues were produced."
            )
        indexed[key] = record
    return indexed


def _business_key(record: ComparedRecord, key_field: str, label: str) -> str:
    names = [name for name, _value in record.values]
    if len(names) != len(set(names)) or key_field not in names:
        raise ComparisonError(
            f"Verification could not match records because a {label} record "
            f"does not contain {key_field} once. "
            "No verification issues were produced."
        )
    value = dict(record.values)[key_field]
    for _name, item in record.values:
        if item is not None and not isinstance(item, str):
            raise ComparisonError(
                "Verification could not compare a value because it was not "
                "text or null. No verification issues were produced."
            )
    if not isinstance(value, str) or value == "":
        raise ComparisonError(
            f"Verification could not match records because a {label} record "
            f"has no {key_field}. No verification issues were produced."
        )
    return value


def _field_differences(
    expected: ComparedRecord, actual: ComparedRecord
) -> tuple[tuple[str, object, object], ...]:
    expected_values = dict(expected.values)
    actual_values = dict(actual.values)
    order = [name for name, _value in expected.values]
    for name, _value in actual.values:
        if name not in expected_values:
            order.append(name)
    differences: list[tuple[str, object, object]] = []
    for name in order:
        expected_value = expected_values.get(name, _MISSING)
        actual_value = actual_values.get(name, _MISSING)
        if expected_value != actual_value:
            differences.append((name, expected_value, actual_value))
    return tuple(differences)


def _render(value: object) -> str:
    if value is _MISSING:
        return ABSENT
    if value is None:
        return NULL_VALUE
    return str(value)


def _render_record(record: ComparedRecord) -> str:
    return ", ".join(f"{name}={display_value(value)}" for name, value in record.values)


def _issue(
    *,
    record_key: str,
    finding: FindingKind,
    field: str,
    expected_value: str,
    found_value: str,
    explanation: str,
) -> ComparisonIssue:
    return ComparisonIssue(
        record_key=record_key,
        finding=finding,
        field=field,
        expected_value=expected_value,
        found_value=found_value,
        check_id=CHECK_IDS[finding],
        check_name=CHECK_NAMES[finding],
        explanation=explanation,
        severity=SEVERITY[finding],
    )


def _missing_issue(
    key: str, record: ComparedRecord, key_field: str, read_phrase: str
) -> ComparisonIssue:
    return _issue(
        record_key=key,
        finding="missing",
        field=key_field,
        expected_value=key,
        found_value=ABSENT,
        explanation=(
            f"The expectation snapshot includes {key}. An independent read of "
            f"{read_phrase} did not find it. "
            f"Expected values: {_render_record(record)}."
        ),
    )


def _unexpected_issue(
    key: str, record: ComparedRecord, key_field: str, read_phrase: str
) -> ComparisonIssue:
    return _issue(
        record_key=key,
        finding="unexpected",
        field=key_field,
        expected_value=ABSENT,
        found_value=key,
        explanation=(
            f"An independent read of {read_phrase} found {key}, which "
            "is not in the expectation snapshot. "
            f"Found values: {_render_record(record)}."
        ),
    )


def _changed_issue(
    key: str,
    field: str,
    expected_value: object,
    found_value: object,
    record_phrase: str,
) -> ComparisonIssue:
    expected_text = _render(expected_value)
    found_text = _render(found_value)
    return _issue(
        record_key=key,
        finding="changed",
        field=field,
        expected_value=expected_text,
        found_value=found_text,
        explanation=(
            f"The {record_phrase} {key} is present, but {field} does not "
            "match the expectation snapshot. "
            f"Expected {expected_text}. Found {found_text}."
        ),
    )


def _write_from_issue(
    issue: ComparisonIssue,
    *,
    stored_id: str | None,
    stored: StoredVerificationFinding | None = None,
) -> FindingWrite:
    return FindingWrite(
        id=stored_id,
        record_key=issue.record_key,
        finding=issue.finding,
        field=issue.field,
        expected_value=issue.expected_value,
        found_value=issue.found_value,
        check_id=issue.check_id,
        check_name=issue.check_name,
        explanation=issue.explanation,
        severity=issue.severity,
        resolution="unreviewed" if stored is None else stored.resolution,
        note="" if stored is None else stored.note,
        obsolete=False,
    )


def obsolete_explanation(
    explanation: str, sentence: str = OBSOLETE_FINDING_SENTENCE
) -> str:
    """Mark a kept finding the latest comparison no longer reports."""
    suffix = f" {sentence}"
    if explanation.endswith(suffix) or explanation == sentence:
        return explanation
    return f"{explanation.rstrip()}{suffix}"


def _retire(
    item: StoredVerificationFinding,
    writes: list[FindingWrite],
    delete_ids: list[str],
    obsolete_sentence: str,
) -> None:
    if item.resolution == "unreviewed" and item.note.strip() == "":
        delete_ids.append(item.id)
        return
    writes.append(
        FindingWrite(
            id=item.id,
            record_key=item.record_key,
            finding=item.finding,
            field=item.field,
            expected_value=item.expected_value,
            found_value=item.found_value,
            check_id=item.check_id,
            check_name=item.check_name,
            explanation=obsolete_explanation(item.explanation, obsolete_sentence),
            severity=item.severity,
            resolution=item.resolution,
            note=item.note,
            obsolete=True,
        )
    )
