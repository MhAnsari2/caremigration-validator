"""Source discovery for a structurally valid CSV.

Profiles the records `parse_csv` already accepted. Observed types are
suggestions from the values in this file. This module does not check a
destination contract, run readiness, transform, load, or open a database.
"""

import re
from dataclasses import dataclass
from datetime import datetime

from app.ingestion import IngestionLimits, parse_csv
from app.source_record import SourceRecord

SAMPLE_ROW_LIMIT = 8
EXAMPLE_LIMIT = 5
# A preview table and its per-column statistics stay bounded. The shipped
# patient contract has 9 columns. Two hundred covers a wide synthetic extract
# without letting a 5 MB header row become thousands of rendered columns.
# Profile ingest does not use this cap.
MAX_DISCOVERY_COLUMNS = 200
SUGGESTION = "Observed from the values in this file. Not a confirmed field type."

_INTEGER = re.compile(r"-?\d+\Z")
_DECIMAL = re.compile(r"-?\d+\.\d+\Z")
_BOOLEAN = frozenset({"true", "false", "yes", "no"})


@dataclass(frozen=True)
class ColumnProfile:
    name: str
    original_name: str
    column_index: int
    non_empty_count: int
    empty_count: int
    distinct_count: int
    max_length: int
    observed_type: str
    suggestion: str
    examples: tuple[str, ...]


@dataclass(frozen=True)
class SampleRow:
    record_number: int
    source_line: int
    values: tuple[str, ...]


@dataclass(frozen=True)
class DiscoveredSource:
    byte_size: int
    record_count: int
    headers: tuple[str, ...]
    original_headers: tuple[str, ...]
    columns: tuple[ColumnProfile, ...]
    sample_rows: tuple[SampleRow, ...]
    sample_row_limit: int
    example_limit: int
    preview_truncated: bool


def discover_csv(
    contents: bytes,
    *,
    limits: IngestionLimits,
    require_records: bool = True,
) -> DiscoveredSource:
    """Preview one CSV. The same parser and size limits as profile ingest apply.

    The column cap applies only here. A wider file is rejected before its data
    rows are read. Header names used for a later profile check are the stripped
    names. `original_headers` keeps the header text as it was parsed. Source
    discovery requires data rows. External export preview may allow a header
    with none.
    """
    parsed = parse_csv(
        contents,
        limits=limits,
        max_columns=MAX_DISCOVERY_COLUMNS,
        require_records=require_records,
    )
    columns = tuple(
        _column(parsed.records, index, name, parsed.original_headers[index])
        for index, name in enumerate(parsed.headers)
    )
    sample = tuple(
        SampleRow(
            record_number=record.record_number,
            source_line=record.source_line,
            values=tuple(item.value for item in record.values),
        )
        for record in parsed.records[:SAMPLE_ROW_LIMIT]
    )
    return DiscoveredSource(
        byte_size=parsed.byte_size,
        record_count=len(parsed.records),
        headers=parsed.headers,
        original_headers=parsed.original_headers,
        columns=columns,
        sample_rows=sample,
        sample_row_limit=SAMPLE_ROW_LIMIT,
        example_limit=EXAMPLE_LIMIT,
        preview_truncated=len(parsed.records) > SAMPLE_ROW_LIMIT,
    )


def _column(
    records: tuple[SourceRecord, ...],
    index: int,
    name: str,
    original_name: str,
) -> ColumnProfile:
    raw_values = [record.values[index].value for record in records]
    kinds: set[str] = set()
    examples: list[str] = []
    seen_examples: set[str] = set()
    empty = 0
    max_length = 0
    for value in raw_values:
        if len(value) > max_length:
            max_length = len(value)
        kind = _kind(value)
        if kind == "empty":
            empty += 1
            continue
        kinds.add(kind)
        if value not in seen_examples and len(examples) < EXAMPLE_LIMIT:
            seen_examples.add(value)
            examples.append(value)
    return ColumnProfile(
        name=name,
        original_name=original_name,
        column_index=index,
        non_empty_count=len(raw_values) - empty,
        empty_count=empty,
        distinct_count=len(set(raw_values)),
        max_length=max_length,
        observed_type=_observed(kinds),
        suggestion=SUGGESTION,
        examples=tuple(examples),
    )


def _kind(value: str) -> str:
    text = value.strip()
    if text == "":
        return "empty"
    if text.casefold() in _BOOLEAN:
        return "boolean"
    if _INTEGER.fullmatch(text):
        return "integer"
    if _DECIMAL.fullmatch(text):
        return "decimal"
    if _iso_date(text):
        return "date"
    return "text"


def _iso_date(text: str) -> bool:
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return False
    return parsed.strftime("%Y-%m-%d") == text


def _observed(kinds: set[str]) -> str:
    if not kinds:
        return "empty"
    if len(kinds) == 1:
        return next(iter(kinds))
    if kinds <= {"integer", "decimal"}:
        return "decimal"
    return "text"
