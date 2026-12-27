"""Decide which eligible records have a valid target form.

Calls the transformer and then the target-format validator. A record with any
failure from either component is rejected once. This module does not persist
a snapshot, open a database, or call HTTP.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.source_record import SourceRecord
from app.target_format import FormatFailure, OutputConstraint, validate_target_record
from app.transform import (
    DATE_ID,
    UNMAPPED_ID,
    FieldRule,
    TransformFailure,
    transform_record,
)

_CHECK_RANK = {
    UNMAPPED_ID: 0,
    DATE_ID: 1,
    "OUT-REQ-01": 2,
    "OUT-DATE-01": 3,
    "OUT-LEN-01": 4,
    "OUT-VAL-01": 5,
}


@dataclass(frozen=True)
class TransformationIssueDraft:
    record_number: int
    source_line: int
    record_key: str
    check_id: str
    check_name: str
    explanation: str
    field: str
    source_value: str
    output_constraint: str


@dataclass(frozen=True)
class AcceptedRecord:
    record_number: int
    source_line: int
    values: tuple[tuple[str, str | None], ...]


@dataclass(frozen=True)
class TransformationResult:
    records_considered: int
    records_rejected: int
    records_accepted: int
    issues: tuple[TransformationIssueDraft, ...]
    accepted: tuple[AcceptedRecord, ...]


def evaluate_transformation(
    records: Sequence[SourceRecord],
    rules: Sequence[FieldRule],
    constraints: Sequence[OutputConstraint],
    key_field: str,
) -> TransformationResult:
    """Transform and validate ``records`` in source-record order.

    The caller passes only the records that readiness marked eligible. Issue
    order is record number, then target-field order, then check rank.
    """
    rule_fields = tuple(rule.field for rule in rules)
    constraint_fields = tuple(item.name for item in constraints)
    if rule_fields != constraint_fields:
        raise ValueError(
            "transformation rules and output constraints must name the same "
            "fields in the same order"
        )
    ordered = tuple(sorted(records, key=lambda record: record.record_number))
    numbers = [record.record_number for record in ordered]
    if len(numbers) != len(set(numbers)):
        raise ValueError("source record numbers must be unique")
    field_index = {name: index for index, name in enumerate(constraint_fields)}
    issues: list[TransformationIssueDraft] = []
    accepted: list[AcceptedRecord] = []
    for record in ordered:
        transformed = transform_record(record, rules)
        record_key = _record_key(record, key_field)
        failures = tuple(
            outcome.failure
            for outcome in transformed.outcomes
            if outcome.failure is not None
        )
        produced = {
            outcome.name: outcome.value
            for outcome in transformed.outcomes
            if outcome.failure is None
        }
        format_failures = validate_target_record(
            produced,
            constraints,
            place=_place(record),
            source_values={item.name: record.field(item.name) for item in record.values},
            skip_fields=frozenset(failure.field for failure in failures),
        )
        record_issues = [
            _from_transform(record, record_key, failure) for failure in failures
        ]
        record_issues.extend(
            _from_format(record, record_key, failure) for failure in format_failures
        )
        record_issues.sort(
            key=lambda issue: (
                field_index[issue.field],
                _CHECK_RANK[issue.check_id],
            )
        )
        if record_issues:
            issues.extend(record_issues)
            continue
        accepted.append(
            AcceptedRecord(
                record_number=record.record_number,
                source_line=record.source_line,
                values=tuple(
                    (outcome.name, outcome.value) for outcome in transformed.outcomes
                ),
            )
        )
    return TransformationResult(
        records_considered=len(ordered),
        records_rejected=len({issue.record_number for issue in issues}),
        records_accepted=len(accepted),
        issues=tuple(issues),
        accepted=tuple(accepted),
    )


def _from_transform(
    record: SourceRecord, record_key: str, failure: TransformFailure
) -> TransformationIssueDraft:
    return TransformationIssueDraft(
        record_number=record.record_number,
        source_line=record.source_line,
        record_key=record_key,
        check_id=failure.check_id,
        check_name=failure.check_name,
        explanation=failure.explanation,
        field=failure.field,
        source_value=failure.source_value,
        output_constraint=failure.output_constraint,
    )


def _from_format(
    record: SourceRecord, record_key: str, failure: FormatFailure
) -> TransformationIssueDraft:
    return TransformationIssueDraft(
        record_number=record.record_number,
        source_line=record.source_line,
        record_key=record_key,
        check_id=failure.check_id,
        check_name=failure.check_name,
        explanation=failure.explanation,
        field=failure.field,
        source_value=failure.source_value,
        output_constraint=failure.output_constraint,
    )


def _record_key(record: SourceRecord, key_field: str) -> str:
    raw = record.field(key_field)
    if raw.strip() == "":
        return f"record-{record.record_number}"
    return raw


def _place(record: SourceRecord) -> str:
    return f"source record {record.record_number} (line {record.source_line})"
