"""Deterministic source-readiness checks.

This module decides whether a source record is fit to migrate. It does not
parse files, open a database, call HTTP, or read the target schema. The same
records and rules always produce the same issues and the same eligible
record numbers.

The checks are the four rules below. Parameters such as the required fields,
the business-key pattern, and the source date pattern come from the versioned
profile. This is not a generic rule engine: an unknown format is refused when
the profile is loaded, rather than interpreted here.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from app.source_record import SourceRecord

REQUIRED_VALUE_ID = "RDY-REQ-01"
BUSINESS_KEY_ID = "RDY-KEY-01"
DUPLICATE_KEY_ID = "RDY-DUP-01"
SOURCE_DATE_ID = "RDY-FMT-01"

REQUIRED_VALUE_NAME = "Required source value is missing"
BUSINESS_KEY_NAME = "Business key is not valid"
DUPLICATE_KEY_NAME = "Business key is duplicated"
SOURCE_DATE_NAME = "Source date is not a valid calendar date"

RULE_COUNT = 4
CALENDAR_DATE_FORM = "calendar_date"
CALENDAR_DATE_PATTERN = "YYYY-MM-DD"
# Other locations named in one duplicate issue. The group size is always stated.
_DUPLICATE_SAMPLE_LIMIT = 3
_HIGH = "high"
_ISO_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True)
class BusinessKeyRule:
    field: str
    pattern: str
    max_length: int


@dataclass(frozen=True)
class CalendarDateRule:
    field: str
    pattern: str


@dataclass(frozen=True)
class ReadinessRules:
    required_fields: tuple[str, ...]
    business_key: BusinessKeyRule
    calendar_dates: tuple[CalendarDateRule, ...]


@dataclass(frozen=True)
class ReadinessIssueDraft:
    record_number: int
    source_line: int
    record_key: str
    check_id: str
    check_name: str
    explanation: str
    severity: str
    field: str
    source_value: str


@dataclass(frozen=True)
class ReadinessRecordOutcome:
    record_number: int
    eligible: bool


@dataclass(frozen=True)
class ReadinessResult:
    records_read: int
    records_rejected: int
    records_eligible: int
    outcomes: tuple[ReadinessRecordOutcome, ...]
    issues: tuple[ReadinessIssueDraft, ...]


def evaluate_readiness(
    records: Sequence[SourceRecord], rules: ReadinessRules
) -> ReadinessResult:
    """Return readiness issues and the records eligible for later transformation.

    Issue order is source-record number, then required fields in profile
    order, then the business key, then source dates in profile order, then
    duplicate keys. A record with several issues is still one rejected record.
    """
    ordered = tuple(sorted(records, key=lambda record: record.record_number))
    numbers = [record.record_number for record in ordered]
    if len(numbers) != len(set(numbers)):
        raise ValueError("source record numbers must be unique")

    pattern = re.compile(rules.business_key.pattern)
    drafts: list[ReadinessIssueDraft] = []
    valid_keys: list[tuple[SourceRecord, str]] = []
    for record in ordered:
        record_key = _record_key(record, rules.business_key.field)
        key_value = record.field(rules.business_key.field)
        key_issue = _business_key_issue(
            record, record_key, key_value, rules.business_key, pattern
        )
        if key_issue is None:
            valid_keys.append((record, key_value))
        else:
            drafts.append(key_issue)
        missing = _missing_required(record, record_key, rules.required_fields)
        drafts.extend(missing)
        skipped = {issue.field for issue in missing}
        drafts.extend(
            _date_issues(record, record_key, rules.calendar_dates, skipped)
        )

    drafts.extend(
        _duplicate_issues(valid_keys, rules.business_key.field)
    )
    drafts.sort(key=lambda issue: _sort_key(issue, rules))
    rejected = {issue.record_number for issue in drafts}
    outcomes = tuple(
        ReadinessRecordOutcome(
            record_number=record.record_number,
            eligible=record.record_number not in rejected,
        )
        for record in ordered
    )
    return ReadinessResult(
        records_read=len(ordered),
        records_rejected=len(rejected),
        records_eligible=len(ordered) - len(rejected),
        outcomes=outcomes,
        issues=tuple(drafts),
    )


def _business_key_issue(
    record: SourceRecord,
    record_key: str,
    value: str,
    rule: BusinessKeyRule,
    pattern: re.Pattern[str],
) -> ReadinessIssueDraft | None:
    place = _place(record)
    if value.strip() == "":
        reason = "is empty" if value == "" else "is only whitespace"
        explanation = (
            f"{rule.field} {reason} on {place}. The business key must match "
            f"{rule.pattern} and be at most {rule.max_length} characters."
        )
    elif len(value) > rule.max_length:
        explanation = (
            f"{rule.field} is {len(value)} characters on {place}. The business "
            f"key must be at most {rule.max_length} characters and match "
            f"{rule.pattern}."
        )
    elif pattern.fullmatch(value) is None:
        explanation = (
            f"{rule.field} on {place} does not match the business-key pattern "
            f"{rule.pattern}. The original value was kept."
        )
    else:
        return None
    return _draft(
        record,
        record_key=record_key,
        check_id=BUSINESS_KEY_ID,
        check_name=BUSINESS_KEY_NAME,
        explanation=explanation,
        field=rule.field,
        source_value=value,
    )


def _missing_required(
    record: SourceRecord, record_key: str, fields: tuple[str, ...]
) -> list[ReadinessIssueDraft]:
    issues: list[ReadinessIssueDraft] = []
    for field in fields:
        value = record.field(field)
        if value.strip() != "":
            continue
        reason = "is empty" if value == "" else "is only whitespace"
        issues.append(
            _draft(
                record,
                record_key=record_key,
                check_id=REQUIRED_VALUE_ID,
                check_name=REQUIRED_VALUE_NAME,
                explanation=(
                    f"{field} {reason} on {_place(record)}. A required source "
                    "value must contain a non-whitespace character before this "
                    "record can be migrated. The original value was kept."
                ),
                field=field,
                source_value=value,
            )
        )
    return issues


def _date_issues(
    record: SourceRecord,
    record_key: str,
    rules: tuple[CalendarDateRule, ...],
    skip_fields: set[str],
) -> list[ReadinessIssueDraft]:
    issues: list[ReadinessIssueDraft] = []
    for rule in rules:
        if rule.field in skip_fields:
            continue
        if rule.pattern != CALENDAR_DATE_PATTERN:
            raise ValueError(
                f"Unsupported source date pattern {rule.pattern!r}. "
                "Readiness does not interpret arbitrary date formats."
            )
        value = record.field(rule.field)
        if value.strip() == "" or _is_calendar_date(value):
            continue
        issues.append(
            _draft(
                record,
                record_key=record_key,
                check_id=SOURCE_DATE_ID,
                check_name=SOURCE_DATE_NAME,
                explanation=(
                    f"{rule.field} on {_place(record)} is not a calendar date "
                    f"in {rule.pattern} form. The original value was kept."
                ),
                field=rule.field,
                source_value=value,
            )
        )
    return issues


def _duplicate_issues(
    valid_keys: list[tuple[SourceRecord, str]], field: str
) -> list[ReadinessIssueDraft]:
    groups: dict[str, list[SourceRecord]] = {}
    for record, value in valid_keys:
        groups.setdefault(value, []).append(record)
    issues: list[ReadinessIssueDraft] = []
    for value in sorted(groups):
        group = sorted(groups[value], key=lambda record: record.record_number)
        if len(group) < 2:
            continue
        group_size = len(group)
        for index, record in enumerate(group):
            issues.append(
                _draft(
                    record,
                    record_key=_record_key(record, field),
                    check_id=DUPLICATE_KEY_ID,
                    check_name=DUPLICATE_KEY_NAME,
                    explanation=_duplicate_explanation(
                        field,
                        record,
                        group_size,
                        _other_location_sample(group, index),
                    ),
                    field=field,
                    source_value=value,
                )
            )
    return issues


def _other_location_sample(
    group: list[SourceRecord], index: int
) -> list[SourceRecord]:
    """The first other records in record-number order, at most the sample limit."""
    sample: list[SourceRecord] = []
    for other_index, other in enumerate(group):
        if other_index == index:
            continue
        sample.append(other)
        if len(sample) == _DUPLICATE_SAMPLE_LIMIT:
            break
    return sample


def _duplicate_explanation(
    field: str,
    record: SourceRecord,
    group_size: int,
    sample: list[SourceRecord],
) -> str:
    omitted = group_size - 1 - len(sample)
    remainder = ""
    if omitted == 1:
        remainder = " 1 more copy is not listed."
    elif omitted > 1:
        remainder = f" {omitted} more copies are not listed."
    return (
        f"{field} on {_place(record)} is one of {group_size} records with this "
        f"business key. Other copies include {_join_places(sample)}.{remainder} "
        "Each business key can appear only once, so every copy is rejected "
        "and none are eligible for transformation."
    )


def _is_calendar_date(value: str) -> bool:
    if _ISO_DAY.fullmatch(value) is None:
        return False
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return False
    return parsed.isoformat() == value


def _draft(
    record: SourceRecord,
    *,
    record_key: str,
    check_id: str,
    check_name: str,
    explanation: str,
    field: str,
    source_value: str,
) -> ReadinessIssueDraft:
    return ReadinessIssueDraft(
        record_number=record.record_number,
        source_line=record.source_line,
        record_key=record_key,
        check_id=check_id,
        check_name=check_name,
        explanation=explanation,
        severity=_HIGH,
        field=field,
        source_value=source_value,
    )


def _record_key(record: SourceRecord, key_field: str) -> str:
    """Issue identity. A blank business key cannot distinguish rows, so use the record number."""
    raw = record.field(key_field)
    if raw.strip() == "":
        return f"record-{record.record_number}"
    return raw


def _place(record: SourceRecord) -> str:
    return f"source record {record.record_number} (line {record.source_line})"


def _join_places(records: list[SourceRecord]) -> str:
    places = [_place(record) for record in records]
    if len(places) == 1:
        return places[0]
    if len(places) == 2:
        return f"{places[0]} and {places[1]}"
    return ", ".join(places[:-1]) + f", and {places[-1]}"


def _sort_key(issue: ReadinessIssueDraft, rules: ReadinessRules) -> tuple[int, int, int]:
    if issue.check_id == REQUIRED_VALUE_ID:
        return (issue.record_number, 0, rules.required_fields.index(issue.field))
    if issue.check_id == BUSINESS_KEY_ID:
        return (issue.record_number, 1, 0)
    if issue.check_id == SOURCE_DATE_ID:
        fields = [rule.field for rule in rules.calendar_dates]
        return (issue.record_number, 2, fields.index(issue.field))
    if issue.check_id == DUPLICATE_KEY_ID:
        return (issue.record_number, 3, 0)
    raise ValueError(f"Unknown readiness check '{issue.check_id}'")
