"""Explicit corrections to stored source values.

A proposal names one stored cell, the value that is stored now, the
replacement, and a reason. This module checks that proposal and builds the
revised records. It does not open a database, parse a file, or decide whether
the replacement will pass readiness or transformation.
"""

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.source_record import SourceRecord, SourceValue

_SYNTHETIC_KEY = re.compile(r"record-(\d+)\Z")

MAX_REASON_LENGTH = 500
MAX_VALUE_LENGTH = 10_000


class CorrectionRejected(Exception):
    """The proposal is not a valid correction. Nothing was changed."""

    def __init__(self, messages: tuple[str, ...]) -> None:
        self.messages = messages
        self.message = " ".join(messages)
        super().__init__(self.message)


class StaleCorrection(Exception):
    """The proposal does not match the value stored for that cell."""

    def __init__(self, messages: tuple[str, ...]) -> None:
        self.messages = messages
        self.message = " ".join(messages)
        super().__init__(self.message)


@dataclass(frozen=True)
class ProposedCorrection:
    record_number: int
    field_name: str
    original_value: str
    corrected_value: str
    reason: str


@dataclass(frozen=True)
class AppliedCorrection:
    record_number: int
    source_line: int
    field_name: str
    original_value: str
    corrected_value: str
    reason: str


@dataclass(frozen=True)
class RecordMatch:
    """Stored rows behind one issue.

    ``ambiguous`` means two different readings could name different rows.
    The caller must not pick one. Several rows in ``records`` are duplicates
    of one key and stay for an explicit choice.
    """

    records: tuple[SourceRecord, ...]
    ambiguous: bool


def match_correction_records(
    records: Sequence[SourceRecord],
    *,
    key_column: str,
    record_key: str,
    record_number: int | None = None,
    source_line: int | None = None,
) -> RecordMatch:
    """Find the stored source rows for an issue.

    Stored record number and source line win when both are present. A
    business key is never read as a row number. The label ``record-<n>``
    identifies a row only when that row's stored key is blank. If a real
    key is also ``record-<n>``, the match is ambiguous and no row is chosen.
    """
    if (record_number is None) != (source_line is None):
        return RecordMatch((), True)
    if record_number is not None and source_line is not None:
        found = tuple(
            record
            for record in records
            if record.record_number == record_number and record.source_line == source_line
        )
        if len(found) == 1:
            return RecordMatch(found, False)
        if len(found) > 1:
            return RecordMatch((), True)
        return RecordMatch((), False)

    key_matches = tuple(
        record
        for record in records
        if _stored_key(record, key_column) == record_key
    )
    synthetic = _blank_key_row(records, key_column, record_key)
    if synthetic is None and key_matches:
        return RecordMatch(key_matches, False)
    if synthetic is not None and not key_matches:
        return RecordMatch((synthetic,), False)
    if synthetic is not None and key_matches:
        same_row = all(
            record.record_number == synthetic.record_number
            and record.source_line == synthetic.source_line
            for record in key_matches
        )
        if same_row and len(key_matches) == 1:
            return RecordMatch(key_matches, False)
        return RecordMatch((), True)
    return RecordMatch((), False)


def apply_corrections(
    records: Sequence[SourceRecord],
    proposals: Sequence[ProposedCorrection],
) -> tuple[tuple[SourceRecord, ...], tuple[AppliedCorrection, ...]]:
    """Return revised records and the corrections that were applied.

    Record order, record numbers, and source lines stay as stored. Only a
    named cell value changes. Raises when the proposal is invalid or stale.
    """
    applied = review_corrections(records, proposals)
    replacements = {
        (item.record_number, item.field_name): item.corrected_value for item in applied
    }
    revised: list[SourceRecord] = []
    for record in records:
        values = tuple(
            SourceValue(
                name=item.name,
                value=replacements.get((record.record_number, item.name), item.value),
                column_index=item.column_index,
            )
            for item in record.values
        )
        revised.append(
            SourceRecord(
                record_number=record.record_number,
                source_line=record.source_line,
                values=values,
            )
        )
    return tuple(revised), applied


def review_corrections(
    records: Sequence[SourceRecord],
    proposals: Sequence[ProposedCorrection],
) -> tuple[AppliedCorrection, ...]:
    """Check proposals against stored cells. Does not build a revised record."""
    if not proposals:
        raise CorrectionRejected(("Provide at least one source correction.",))
    by_number = {record.record_number: record for record in records}
    invalid: list[str] = []
    stale: list[str] = []
    seen: set[tuple[int, str]] = set()
    applied: list[AppliedCorrection] = []
    for proposal in proposals:
        problem = _shape_problem(proposal)
        if problem is not None:
            invalid.append(problem)
            continue
        identity = (proposal.record_number, proposal.field_name)
        if identity in seen:
            invalid.append(
                f"Record {proposal.record_number} field {proposal.field_name} "
                "is listed more than once."
            )
            continue
        seen.add(identity)
        record = by_number.get(proposal.record_number)
        if record is None:
            invalid.append(
                f"Record {proposal.record_number} is not in the stored source."
            )
            continue
        stored = _field_value(record, proposal.field_name)
        if stored is None:
            invalid.append(
                f"Record {proposal.record_number} has no stored source field "
                f"{proposal.field_name}."
            )
            continue
        if stored != proposal.original_value:
            stale.append(
                f"Record {proposal.record_number} field {proposal.field_name} "
                "is stored as "
                f"{_quoted(stored)}. The correction still says "
                f"{_quoted(proposal.original_value)}. Review the stored value again."
            )
            continue
        if proposal.corrected_value == stored:
            invalid.append(
                f"Record {proposal.record_number} field {proposal.field_name} "
                f"is already {_quoted(stored)}. A correction has to change the stored value."
            )
            continue
        applied.append(
            AppliedCorrection(
                record_number=record.record_number,
                source_line=record.source_line,
                field_name=proposal.field_name,
                original_value=stored,
                corrected_value=proposal.corrected_value,
                reason=proposal.reason,
            )
        )
    if invalid:
        raise CorrectionRejected(tuple(invalid + stale))
    if stale:
        raise StaleCorrection(tuple(stale))
    return tuple(sorted(applied, key=lambda item: (item.record_number, item.field_name)))


def correction_fingerprint(items: Sequence[AppliedCorrection]) -> str:
    """Identity of a correction set. Order does not matter."""
    rows = [
        [
            item.record_number,
            item.field_name,
            item.original_value,
            item.corrected_value,
            item.reason,
        ]
        for item in sorted(items, key=lambda item: (item.record_number, item.field_name))
    ]
    return json.dumps(rows, ensure_ascii=False, separators=(",", ":"))


def canonical_revised_json(
    source_run_id: str,
    generation: int,
    records: Sequence[SourceRecord],
    corrections: Sequence[AppliedCorrection],
) -> str:
    """Canonical document of a revised input. The hash is SHA-256 of this text."""
    document = {
        "corrections": [
            {
                "corrected_value": item.corrected_value,
                "field_name": item.field_name,
                "original_value": item.original_value,
                "reason": item.reason,
                "record_number": item.record_number,
                "source_line": item.source_line,
            }
            for item in sorted(
                corrections, key=lambda item: (item.record_number, item.field_name)
            )
        ],
        "generation": generation,
        "records": [
            {
                "fields": [
                    {
                        "column_index": value.column_index,
                        "name": value.name,
                        "value": value.value,
                    }
                    for value in record.values
                ],
                "record_number": record.record_number,
                "source_line": record.source_line,
            }
            for record in sorted(records, key=lambda record: record.record_number)
        ],
        "source_run_id": source_run_id,
    }
    return json.dumps(document, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def content_hash(canonical_json: str) -> str:
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


def _shape_problem(proposal: ProposedCorrection) -> str | None:
    label = f"Record {proposal.record_number} field {proposal.field_name or '(blank)'}"
    if (
        not isinstance(proposal.record_number, int)
        or isinstance(proposal.record_number, bool)
        or proposal.record_number < 1
    ):
        return "Each correction needs a source record number of 1 or greater."
    if (
        not isinstance(proposal.field_name, str)
        or proposal.field_name == ""
        or proposal.field_name != proposal.field_name.strip()
        or _has_null(proposal.field_name)
    ):
        return f"{label} needs the stored source field name, without surrounding spaces."
    for value, name in (
        (proposal.original_value, "original value"),
        (proposal.corrected_value, "corrected value"),
    ):
        if not isinstance(value, str) or _has_null(value) or len(value) > MAX_VALUE_LENGTH:
            return (
                f"{label} {name} is too long or contains a null character. "
                "The stored value was not changed."
            )
    reason = proposal.reason
    if (
        not isinstance(reason, str)
        or reason != reason.strip()
        or not (1 <= len(reason) <= MAX_REASON_LENGTH)
        or _has_null(reason)
    ):
        return (
            f"{label} needs a reason of 1 to {MAX_REASON_LENGTH} characters, "
            "without surrounding spaces. A review note is not a source correction."
        )
    return None


def _stored_key(record: SourceRecord, key_column: str) -> str | None:
    try:
        return record.field(key_column)
    except KeyError:
        return None


def _blank_key_row(
    records: Sequence[SourceRecord], key_column: str, record_key: str
) -> SourceRecord | None:
    """The row a blank business key was labeled with, when that label is unique."""
    found = _SYNTHETIC_KEY.fullmatch(record_key)
    if found is None:
        return None
    number = int(found.group(1))
    numbered = [record for record in records if record.record_number == number]
    if len(numbered) != 1:
        return None
    stored = _stored_key(numbered[0], key_column)
    if stored is None or stored.strip() != "":
        return None
    return numbered[0]


def _field_value(record: SourceRecord, name: str) -> str | None:
    for item in record.values:
        if item.name == name:
            return item.value
    return None


def _has_null(value: str) -> bool:
    return "\x00" in value


def _quoted(value: str) -> str:
    if value == "":
        return "(empty)"
    return f"'{value}'"
