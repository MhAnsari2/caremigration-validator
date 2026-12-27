"""CSV ingestion.

Parses one UTF-8 CSV into neutral source records and enforces the file-size
and row-count limits. Source text is preserved. `parse_csv` accepts any
structurally valid header. `ingest_csv` then requires a known profile's
column names. This module does not apply readiness rules, write to a
database, or import the HTTP layer.
"""

import csv
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from app.source_record import IngestedSource, SourceRecord, SourceValue


class IngestionRejected(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class IngestionLimits:
    max_file_size_bytes: int
    max_rows: int


@dataclass(frozen=True)
class ParsedCsv:
    """A structurally valid CSV. Headers are source names, not profile fields.

    `headers` are the normalized names used for profile matching. `original_headers`
    are the header cells as parsed, including surrounding spaces.
    """

    byte_size: int
    headers: tuple[str, ...]
    original_headers: tuple[str, ...]
    records: tuple[SourceRecord, ...]


def parse_csv(
    contents: bytes,
    *,
    limits: IngestionLimits,
    accept_headers: Callable[[tuple[str, ...]], None] | None = None,
    max_columns: int | None = None,
    require_records: bool = True,
) -> ParsedCsv:
    """Parse `contents` without requiring known business column names.

    Each header is kept as parsed and also as a stripped name. Profile matching,
    duplicate checks, and case-ambiguity checks use the stripped name. Cell
    values are parsed CSV text, including spaces. `accept_headers` runs after
    the header is structurally valid and before data rows are read. `max_columns`
    rejects a wider header before those rows are read. Profile ingest leaves it
    unset. Source migration and source discovery require at least one data row.
    An external target export may set `require_records` false so a structurally
    valid header with no data rows is zero records. An empty or whitespace-only
    file is still rejected.
    """
    if limits.max_file_size_bytes < 1 or limits.max_rows < 1:
        raise ValueError("ingestion limits must be positive.")
    if max_columns is not None and max_columns < 1:
        raise ValueError("max_columns must be positive when set.")
    if len(contents) > limits.max_file_size_bytes:
        raise IngestionRejected("file_too_large", _size_message(limits.max_file_size_bytes))

    try:
        text = contents.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise IngestionRejected(
            "invalid_encoding", "The source file is not valid UTF-8."
        ) from error
    if not text.strip():
        raise IngestionRejected("empty_file", "The source file is empty.")
    if "\x00" in text:
        # PostgreSQL JSONB cannot store a null character. Reject it here so
        # the request fails before a run row is inserted.
        raise IngestionRejected("null_character", NULL_CHARACTER_MESSAGE)

    buffer = _LineBuffer(text)
    reader = csv.reader(buffer, strict=True)
    rows = _iter_rows(reader)
    try:
        header = next(rows)
    except StopIteration as error:
        raise IngestionRejected("empty_file", "The source file is empty.") from error
    headers, original_headers = _structural_headers(header)
    if max_columns is not None:
        _reject_too_many_columns(len(headers), max_columns)
    if accept_headers is not None:
        accept_headers(headers)
    previous_end = buffer.line_number

    records: list[SourceRecord] = []
    for row in rows:
        end_line = buffer.line_number
        start_line = previous_end + 1
        previous_end = end_line
        if len(row) != len(headers):
            raise IngestionRejected(
                "inconsistent_columns",
                (
                    f"Row {start_line} has {_column_count(len(row))} but the header "
                    f"declares {_column_count(len(headers))}."
                ),
            )
        if len(records) >= limits.max_rows:
            raise IngestionRejected(
                "too_many_rows",
                f"The source file exceeds the {limits.max_rows} row limit.",
            )
        records.append(
            SourceRecord(
                record_number=len(records) + 1,
                source_line=start_line,
                values=tuple(
                    SourceValue(name=name, value=value, column_index=index)
                    for index, (name, value) in enumerate(zip(headers, row, strict=True))
                ),
            )
        )
    if not records and require_records:
        raise IngestionRejected(
            "empty_file", "The source file has a header but no records."
        )
    return ParsedCsv(
        byte_size=len(contents),
        headers=headers,
        original_headers=original_headers,
        records=tuple(records),
    )


def ingest_csv(
    contents: bytes,
    *,
    field_names: tuple[str, ...],
    profile_id: str,
    profile_version: str,
    limits: IngestionLimits,
) -> IngestedSource:
    """Parse `contents` against the profile's source column names.

    Header order may differ from the profile. Column presence must match it
    exactly. Data values are returned as parsed CSV text, including spaces.
    """
    if not field_names or len(field_names) != len(set(field_names)):
        raise ValueError("field_names must be a non-empty set of unique names.")

    def accept(headers: tuple[str, ...]) -> None:
        _require_known_columns(headers, field_names)

    parsed = parse_csv(contents, limits=limits, accept_headers=accept)
    return IngestedSource(
        profile_id=profile_id,
        profile_version=profile_version,
        byte_size=parsed.byte_size,
        headers=parsed.headers,
        records=parsed.records,
    )


NULL_CHARACTER_MESSAGE = (
    "The source file contains a null character, which cannot be stored."
)


def discovery_header_names(
    original_cells: Sequence[str], *, max_columns: int
) -> tuple[str, ...]:
    """Apply the source-discovery header rules without reading a CSV body.

    Empty cells, exact duplicates, case-insensitive ambiguity, null characters,
    and the discovery column cap are the same restrictions `parse_csv` uses.
    """
    if max_columns < 1:
        raise ValueError("max_columns must be positive.")
    if any("\x00" in cell for cell in original_cells):
        raise IngestionRejected("null_character", NULL_CHARACTER_MESSAGE)
    names, _original = _structural_headers(list(original_cells))
    _reject_too_many_columns(len(names), max_columns)
    return names


def _reject_too_many_columns(count: int, max_columns: int) -> None:
    if count > max_columns:
        raise IngestionRejected(
            "too_many_columns",
            (
                f"The source file has {count} columns. "
                f"Discovery accepts at most {max_columns} columns."
            ),
        )


def _structural_headers(row: list[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return normalized names and the original header cells.

    Normalization strips surrounding spaces once. Duplicate and case-ambiguous
    checks use those stripped names, so `MRN` and ` MRN ` are one column name.
    """
    original = tuple(row)
    names = [cell.strip() for cell in row]
    if any(name == "" for name in names):
        raise IngestionRejected(
            "missing_header", "The source file has an empty header column."
        )
    exact: set[str] = set()
    folded: dict[str, str] = {}
    for name in names:
        if name in exact:
            raise IngestionRejected(
                "duplicate_header", f"The header column '{name}' is duplicated."
            )
        key = name.casefold()
        previous = folded.get(key)
        if previous is not None:
            raise IngestionRejected(
                "ambiguous_header",
                (
                    f"The header columns '{previous}' and '{name}' are ambiguous "
                    "because they match when letter case is ignored."
                ),
            )
        exact.add(name)
        folded[key] = name
    return tuple(names), original


def _require_known_columns(names: tuple[str, ...], field_names: tuple[str, ...]) -> None:
    seen = set(names)
    missing = [name for name in field_names if name not in seen]
    if missing:
        if len(missing) == 1:
            detail = f"header column '{missing[0]}'"
        else:
            detail = "header columns: " + ", ".join(missing)
        raise IngestionRejected(
            "missing_header", f"The source file is missing {detail}."
        )
    expected = set(field_names)
    unexpected = [name for name in names if name not in expected]
    if unexpected:
        if len(unexpected) == 1:
            detail = f"column '{unexpected[0]}'"
        else:
            detail = "columns: " + ", ".join(unexpected)
        raise IngestionRejected(
            "unexpected_header", f"The source file has an unexpected {detail}."
        )


def _iter_rows(reader: csv.reader):
    while True:
        try:
            yield next(reader)
        except StopIteration:
            return
        except csv.Error as error:
            raise IngestionRejected(
                "malformed_csv", f"The source file is not valid CSV ({error})."
            ) from error


def _column_count(count: int) -> str:
    noun = "column" if count == 1 else "columns"
    return f"{count} {noun}"


def _size_message(max_bytes: int) -> str:
    megabyte = 1024 * 1024
    if max_bytes % megabyte == 0:
        return f"The source file exceeds the {max_bytes // megabyte} MB upload limit."
    return f"The source file exceeds the {max_bytes} byte upload limit."


def _csv_physical_lines(text: str) -> list[str]:
    """Split on CSV newlines only, keeping the separator on each line.

    CSV treats CR, LF, and CRLF as line breaks. Other Unicode line boundaries
    (U+2028, U+2029, NEL, vertical tab, form feed) stay inside the field.
    """
    lines: list[str] = []
    start = 0
    index = 0
    length = len(text)
    while index < length:
        character = text[index]
        if character == "\n":
            index += 1
            lines.append(text[start:index])
            start = index
        elif character == "\r":
            index += 2 if index + 1 < length and text[index + 1] == "\n" else 1
            lines.append(text[start:index])
            start = index
        else:
            index += 1
    if start < length:
        lines.append(text[start:])
    return lines


class _LineBuffer:
    """Yield CSV physical lines and remember how many have been consumed."""

    def __init__(self, text: str) -> None:
        self._lines = _csv_physical_lines(text)
        self._index = 0
        self.line_number = 0

    def __iter__(self) -> "_LineBuffer":
        return self

    def __next__(self) -> str:
        if self._index >= len(self._lines):
            raise StopIteration
        line = self._lines[self._index]
        self._index += 1
        self.line_number += 1
        return line
