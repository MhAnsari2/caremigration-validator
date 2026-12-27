"""Deterministic transformation of one source record.

This module applies the profile's field operations and nothing else. It does
not check target lengths or allowed values, open a database, call HTTP, or
read a file. The same record and rules always produce the same values and
the same failures.

Operations are fixed:

- ``copy`` keeps the source text exactly, including surrounding spaces.
- ``trim`` removes leading and trailing whitespace and keeps internal spaces.
  A value that is empty after trimming becomes no target value. It is not
  replaced with a placeholder.
- ``calendar_date`` accepts only an exact ``YYYY-MM-DD`` calendar date and
  emits that same representation. Spaces are not removed to make a date pass.
- ``map`` trims, then looks up an exact configured entry. An unlisted code is
  a failure. It is not replaced with another code.

A failure means that field has no target value. Other fields are still
produced so a later check can report every problem on the record.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from app.source_record import SourceRecord

UNMAPPED_ID = "TRN-MAP-01"
DATE_ID = "TRN-DATE-01"
DATE_NAME = "Date cannot be represented"
DATE_REPRESENTATION = "YYYY-MM-DD"
_ISO_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True)
class CopyRule:
    field: str


@dataclass(frozen=True)
class TrimRule:
    field: str


@dataclass(frozen=True)
class CalendarDateRule:
    field: str
    representation: str


@dataclass(frozen=True)
class MapEntry:
    source: str
    target: str


@dataclass(frozen=True)
class MapRule:
    field: str
    entries: tuple[MapEntry, ...]


FieldRule = CopyRule | TrimRule | CalendarDateRule | MapRule


@dataclass(frozen=True)
class TransformFailure:
    field: str
    check_id: str
    check_name: str
    explanation: str
    source_value: str
    output_constraint: str


@dataclass(frozen=True)
class FieldOutcome:
    name: str
    value: str | None
    failure: TransformFailure | None


@dataclass(frozen=True)
class TransformedRecord:
    record_number: int
    source_line: int
    outcomes: tuple[FieldOutcome, ...]


def transform_record(
    record: SourceRecord, rules: Sequence[FieldRule]
) -> TransformedRecord:
    """Apply ``rules`` in order. Each rule names a different source field."""
    names = [rule.field for rule in rules]
    if len(names) != len(set(names)):
        raise ValueError("transformation rules must name each field once")
    outcomes = tuple(_apply(record, rule) for rule in rules)
    return TransformedRecord(
        record_number=record.record_number,
        source_line=record.source_line,
        outcomes=outcomes,
    )


def _apply(record: SourceRecord, rule: FieldRule) -> FieldOutcome:
    raw = record.field(rule.field)
    if isinstance(rule, CopyRule):
        return FieldOutcome(rule.field, raw, None)
    if isinstance(rule, TrimRule):
        trimmed = raw.strip()
        return FieldOutcome(rule.field, trimmed if trimmed != "" else None, None)
    if isinstance(rule, CalendarDateRule):
        return _date_outcome(record, rule, raw)
    if isinstance(rule, MapRule):
        return _map_outcome(record, rule, raw)
    raise ValueError(f"Unsupported transformation rule for '{rule}'.")


def _date_outcome(
    record: SourceRecord, rule: CalendarDateRule, raw: str
) -> FieldOutcome:
    if rule.representation != DATE_REPRESENTATION:
        raise ValueError(
            f"Unsupported date representation {rule.representation!r}. "
            "Transformation does not invent date formats."
        )
    if raw == "":
        return FieldOutcome(rule.field, None, None)
    canonical = _canonical_date(raw)
    if canonical is None:
        place = _place(record)
        return FieldOutcome(
            rule.field,
            None,
            TransformFailure(
                field=rule.field,
                check_id=DATE_ID,
                check_name=DATE_NAME,
                explanation=(
                    f"{rule.field} on {place} cannot be represented as "
                    f"{rule.representation}. The original value was kept and "
                    "was not rewritten."
                ),
                source_value=raw,
                output_constraint=(
                    f"{rule.field} is a calendar date represented as "
                    f"{rule.representation}"
                ),
            ),
        )
    return FieldOutcome(rule.field, canonical, None)


def _map_outcome(record: SourceRecord, rule: MapRule, raw: str) -> FieldOutcome:
    trimmed = raw.strip()
    if trimmed == "":
        return FieldOutcome(rule.field, None, None)
    table = {entry.source: entry.target for entry in rule.entries}
    mapped = table.get(trimmed)
    if mapped is None:
        targets = _unique_in_order(entry.target for entry in rule.entries)
        listed = ", ".join(targets)
        return FieldOutcome(
            rule.field,
            None,
            TransformFailure(
                field=rule.field,
                check_id=UNMAPPED_ID,
                check_name=_unmapped_code_name(rule.field),
                explanation=(
                    f"{rule.field} on {_place(record)} has no configured mapping. "
                    "The original value was kept and was not replaced with "
                    "another code."
                ),
                source_value=raw,
                output_constraint=(
                    f"{rule.field} maps to one of {listed}"
                    if listed
                    else f"{rule.field} has no configured mapping"
                ),
            ),
        )
    return FieldOutcome(rule.field, mapped, None)


def _unmapped_code_name(field: str) -> str:
    """Name TRN-MAP-01 from the destination field.

    ``administrative_sex`` stays ``Administrative sex code is not mapped``.
    A stored historical issue is not rewritten by this title.
    """
    label = field.replace("_", " ").capitalize()
    return f"{label} code is not mapped"


def _canonical_date(value: str) -> str | None:
    if _ISO_DAY.fullmatch(value) is None:
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed.isoformat()


def _unique_in_order(values) -> tuple[str, ...]:
    seen: list[str] = []
    for value in values:
        if value not in seen:
            seen.append(value)
    return tuple(seen)


def _place(record: SourceRecord) -> str:
    return f"source record {record.record_number} (line {record.source_line})"
