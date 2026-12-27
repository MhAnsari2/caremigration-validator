"""Read an exported synthetic target CSV for comparison.

This module parses with the existing CSV reader and discovery limits, then
builds comparison records. It does not open a database, write a destination,
trim values, apply code tables, or repair a value the declared format rejects.

Null handling and date formats come only from the submitted document. A cell
is compared as parsed, including surrounding spaces, unless that document
says the cell is null or a date that matches its format exactly.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass

from app.comparison import ComparedRecord
from app.discovery import MAX_DISCOVERY_COLUMNS, discover_csv
from app.ingestion import IngestionLimits, ParsedCsv, parse_csv
from app.mapping import DATE_FORMATS, accepted_calendar_date, suggest_mappings
from app.mapping import MappingSuggestion
from app.profiles import ProfileDefinition
from app.source_record import SourceRecord

_DOCUMENT_KEYS = frozenset(
    {
        "profile_id",
        "profile_version",
        "empty_is_null",
        "null_token",
        "fields",
        "ignored_columns",
    }
)
_FIELD_KEYS = frozenset(
    {"destination_field", "source_column", "absent", "date_format"}
)
_VALUE_PREVIEW = 80


class ExternalMappingRejected(Exception):
    """The document cannot be used. No comparison was started."""

    def __init__(self, errors: tuple[str, ...]) -> None:
        self.errors = errors
        self.message = " ".join(errors)
        super().__init__(self.message)


class RepresentationRejected(Exception):
    """A mapped cell does not match the declared representation.

    The comparison must fail without publishing new counts. The cell is not
    rewritten into something the snapshot might match.
    """

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class ExternalFieldBinding:
    destination_field: str
    source_column: str | None
    absent: bool
    date_format: str | None


@dataclass(frozen=True)
class ValidatedExternalMapping:
    profile_id: str
    profile_version: str
    empty_is_null: bool
    null_token: str | None
    fields: tuple[ExternalFieldBinding, ...]
    ignored_columns: tuple[str, ...]
    headers: tuple[str, ...]
    original_headers: tuple[str, ...]

    def document(self) -> dict[str, object]:
        """Canonical rules. Field order follows the destination contract."""
        return {
            "profile_id": self.profile_id,
            "profile_version": self.profile_version,
            "empty_is_null": self.empty_is_null,
            "null_token": self.null_token,
            "fields": [
                {
                    "destination_field": field.destination_field,
                    "source_column": field.source_column,
                    "absent": field.absent,
                    "date_format": field.date_format,
                }
                for field in self.fields
            ],
            "ignored_columns": list(self.ignored_columns),
        }


@dataclass(frozen=True)
class ExternalMappingResult:
    accepted: bool
    errors: tuple[str, ...]
    mapping: ValidatedExternalMapping | None


def content_hash(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def mapping_hash(document: dict[str, object]) -> str:
    encoded = json.dumps(
        document, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return content_hash(encoded)


def preview_csv(contents: bytes, *, limits: IngestionLimits):
    """Discovery preview. A header with no data rows is zero records."""
    return discover_csv(contents, limits=limits, require_records=False)


def parse_export(contents: bytes, *, limits: IngestionLimits) -> ParsedCsv:
    """Parse an exported target CSV. A header with no data rows is zero records."""
    return parse_csv(
        contents,
        limits=limits,
        max_columns=MAX_DISCOVERY_COLUMNS,
        require_records=False,
    )


def validate_external_mapping(
    document: object,
    headers: Sequence[str],
    original_headers: Sequence[str],
    profile: ProfileDefinition,
) -> ExternalMappingResult:
    """Check an explicit export mapping. Suggestions are not applied here."""
    errors: list[str] = []
    if not isinstance(document, dict):
        return ExternalMappingResult(False, ("The export mapping must be an object.",), None)
    unknown = sorted(set(document) - _DOCUMENT_KEYS)
    missing = [key for key in sorted(_DOCUMENT_KEYS) if key not in document]
    if missing:
        errors.append("The export mapping is missing " + ", ".join(missing) + ".")
    if unknown:
        errors.append(
            "The export mapping has unsupported properties: " + ", ".join(unknown) + "."
        )
    if errors:
        return ExternalMappingResult(False, tuple(errors), None)
    if document["profile_id"] != profile.id or document["profile_version"] != profile.version:
        errors.append(
            f"The export mapping is for {document['profile_id']} "
            f"{document['profile_version']}. This run uses {profile.id} {profile.version}."
        )
    empty_is_null = document["empty_is_null"]
    null_token = document["null_token"]
    if not isinstance(empty_is_null, bool):
        errors.append("empty_is_null must be true or false. It has no default.")
    if null_token is not None and not isinstance(null_token, str):
        errors.append("null_token must be an exact text value or null.")
    elif isinstance(null_token, str) and null_token == "":
        errors.append(
            "null_token must be a non-empty exact value, or null when no token is used."
        )
    fields = document["fields"]
    ignored = document["ignored_columns"]
    if not isinstance(fields, list):
        errors.append("fields must be a list with one entry for every destination field.")
        fields = []
    if not isinstance(ignored, list) or not all(isinstance(item, str) for item in ignored):
        errors.append("ignored_columns must be a list of column names.")
        ignored = []
    header_tuple = tuple(headers)
    header_set = set(header_tuple)
    if len(header_tuple) != len(header_set):
        errors.append("Export headers must already be unique.")
    bindings, field_errors = _fields(fields, profile, header_set)
    errors.extend(field_errors)
    mapped_columns = [
        binding.source_column
        for binding in bindings
        if binding.source_column is not None
    ]
    if len(mapped_columns) != len(set(mapped_columns)):
        errors.append("Each export column can be mapped to only one destination field.")
    ignored_names = tuple(ignored)
    unknown_ignored = [name for name in ignored_names if name not in header_set]
    if unknown_ignored:
        errors.append(
            "ignored_columns names columns that are not in the file: "
            + ", ".join(unknown_ignored)
            + "."
        )
    overlap = sorted(set(mapped_columns) & set(ignored_names))
    if overlap:
        errors.append(
            "A column cannot be mapped and ignored: " + ", ".join(overlap) + "."
        )
    accounted = set(mapped_columns) | set(ignored_names)
    leftover = [name for name in header_tuple if name not in accounted]
    if leftover:
        errors.append(
            "Every export column must be mapped or explicitly ignored. "
            "Unassigned columns: " + ", ".join(leftover) + "."
        )
    if errors or not isinstance(empty_is_null, bool):
        return ExternalMappingResult(False, tuple(errors), None)
    token = null_token if isinstance(null_token, str) else None
    ordered = _ordered(bindings, profile)
    ignored_sorted = tuple(sorted(set(ignored_names)))
    mapping = ValidatedExternalMapping(
        profile_id=profile.id,
        profile_version=profile.version,
        empty_is_null=empty_is_null,
        null_token=token,
        fields=ordered,
        ignored_columns=ignored_sorted,
        headers=header_tuple,
        original_headers=tuple(original_headers),
    )
    return ExternalMappingResult(True, (), mapping)


def suggestions_for(
    headers: Sequence[str], profile: ProfileDefinition
) -> tuple[MappingSuggestion, ...]:
    """Unconfirmed name matches from the mapping module. Not a mapping."""
    return suggest_mappings(headers, profile)


def read_compared_records(
    records: Sequence[SourceRecord], mapping: ValidatedExternalMapping
) -> tuple[ComparedRecord, ...]:
    """Build comparison records without trimming or repairing cells."""
    compared: list[ComparedRecord] = []
    for record in records:
        values: list[tuple[str, str | None]] = []
        for binding in mapping.fields:
            if binding.absent or binding.source_column is None:
                continue
            raw = record.field(binding.source_column)
            values.append(
                (
                    binding.destination_field,
                    _cell(raw, binding, mapping, record),
                )
            )
        compared.append(ComparedRecord(values=tuple(values)))
    return tuple(compared)


def _fields(
    rows: list[object], profile: ProfileDefinition, headers: set[str]
) -> tuple[list[ExternalFieldBinding], list[str]]:
    by_name = {field.name: field for field in profile.target_fields}
    errors: list[str] = []
    bindings: list[ExternalFieldBinding] = []
    seen: set[str] = set()
    for index, row in enumerate(rows, start=1):
        label = f"Export field {index}"
        if not isinstance(row, dict):
            errors.append(f"{label} must be an object.")
            continue
        unknown = sorted(set(row) - _FIELD_KEYS)
        missing = [key for key in sorted(_FIELD_KEYS) if key not in row]
        if missing or unknown:
            if missing:
                errors.append(f"{label} is missing " + ", ".join(missing) + ".")
            if unknown:
                errors.append(
                    f"{label} has unsupported properties: " + ", ".join(unknown) + "."
                )
            continue
        name = row["destination_field"]
        if not isinstance(name, str) or name not in by_name:
            errors.append(f"{label} does not name a destination field on this contract.")
            continue
        if name in seen:
            errors.append(f"{name} is listed more than once.")
            continue
        seen.add(name)
        field = by_name[name]
        binding, field_errors = _binding(name, field, row, headers, profile.key_field)
        errors.extend(field_errors)
        if binding is not None:
            bindings.append(binding)
    missing_fields = [field.name for field in profile.target_fields if field.name not in seen]
    if missing_fields:
        errors.append(
            "The export mapping must include every destination field. Missing: "
            + ", ".join(missing_fields)
            + "."
        )
    return bindings, errors


def _binding(
    name: str,
    field,
    row: dict,
    headers: set[str],
    key_field: str,
) -> tuple[ExternalFieldBinding | None, list[str]]:
    source_column = row["source_column"]
    absent = row["absent"]
    date_format = row["date_format"]
    errors: list[str] = []
    if not isinstance(absent, bool):
        return None, [f"{name} must state absent as true or false."]
    if source_column is not None and not isinstance(source_column, str):
        return None, [f"{name} source_column must be a column name or null."]
    if date_format is not None and not isinstance(date_format, str):
        return None, [f"{name} date_format must be a format name or null."]
    required = field.required or name == key_field
    if absent:
        if source_column is not None or date_format is not None:
            errors.append(
                f"{name} is marked absent, so it cannot name a column or a date format."
            )
        if required:
            role = "the business key" if name == key_field else "required"
            errors.append(f"{name} is {role} and must be mapped to an export column.")
        if errors:
            return None, errors
        return ExternalFieldBinding(name, None, True, None), []
    if not isinstance(source_column, str) or source_column == "":
        if required:
            role = "the business key" if name == key_field else "required"
            errors.append(f"{name} is {role} and must be mapped to an export column.")
        else:
            errors.append(
                f"{name} is not mapped. Map an export column or mark this optional field absent."
            )
        return None, errors
    if source_column not in headers:
        errors.append(f"{name} is mapped to '{source_column}', which is not an export column.")
    if field.type_name == "date":
        if date_format not in DATE_FORMATS:
            errors.append(
                f"{name} needs an explicit date format. Choose one of "
                + ", ".join(DATE_FORMATS)
                + "."
            )
    elif date_format is not None:
        errors.append(f"{name} is not a date, so it cannot declare a date format.")
    if errors:
        return None, errors
    return (
        ExternalFieldBinding(
            destination_field=name,
            source_column=source_column,
            absent=False,
            date_format=date_format if field.type_name == "date" else None,
        ),
        [],
    )


def _ordered(
    bindings: list[ExternalFieldBinding], profile: ProfileDefinition
) -> tuple[ExternalFieldBinding, ...]:
    by_name = {binding.destination_field: binding for binding in bindings}
    return tuple(by_name[field.name] for field in profile.target_fields)


def _cell(
    raw: str,
    binding: ExternalFieldBinding,
    mapping: ValidatedExternalMapping,
    record: SourceRecord,
) -> str | None:
    if mapping.null_token is not None and raw == mapping.null_token:
        return None
    if raw == "" and mapping.empty_is_null:
        return None
    if raw == "":
        return ""
    if binding.date_format is None:
        return raw
    converted = accepted_calendar_date(raw, binding.date_format)
    if converted is None:
        preview = raw if len(raw) <= _VALUE_PREVIEW else raw[:_VALUE_PREVIEW] + "…"
        raise RepresentationRejected(
            f"Record {record.record_number} {binding.destination_field} does not match "
            f"the declared date format {binding.date_format}. The cell was '{preview}'. "
            "It was not rewritten. No comparison counts were published."
        )
    return converted
