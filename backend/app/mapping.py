"""Explicit source-to-destination column mapping.

A mapping is a reviewed document. This module validates it against the
discovered headers and the selected destination contract, projects source
records onto the profile's source fields, and builds the transformation rules
for coded fields. It does not parse CSV, open a database, call HTTP, or apply
a suggestion on its own.

Date values are rewritten only when they match the selected format exactly.
Coded values are rewritten only by the reviewed code table, during
transformation. An absent optional field is not the same as an empty cell.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from app.profiles import ProfileDefinition
from app.readiness import ReadinessIssueDraft
from app.source_record import SourceRecord, SourceValue
from app.transform import (
    DATE_REPRESENTATION,
    CopyRule,
    FieldRule,
    MapEntry,
    MapRule,
    TrimRule,
)
from app.transform import CalendarDateRule as TransformationDateRule
from app.transformation import TransformationIssueDraft

CODE_VALUE_LIMIT = 40
_CODE_VALUE_LENGTH = 200
_TOKEN = re.compile(r"[^a-z0-9]+")

DATE_FORMATS: tuple[str, ...] = (
    "YYYY-MM-DD",
    "MM/DD/YYYY",
    "DD/MM/YYYY",
    "YYYY/MM/DD",
    "MM-DD-YYYY",
    "DD-MM-YYYY",
    "YYYYMMDD",
)
_STRPTIME = {
    "MM/DD/YYYY": "%m/%d/%Y",
    "DD/MM/YYYY": "%d/%m/%Y",
    "YYYY/MM/DD": "%Y/%m/%d",
    "MM-DD-YYYY": "%m-%d-%Y",
    "DD-MM-YYYY": "%d-%m-%Y",
    "YYYYMMDD": "%Y%m%d",
}
_ISO_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Conservative name aliases. A match is a suggestion, never a mapping.
_ALIASES: dict[str, frozenset[str]] = {
    "patient_ref": frozenset({"patientref", "patientid", "mrn", "id"}),
    "family_name": frozenset({"familyname", "lastname", "last", "surname"}),
    "given_name": frozenset({"givenname", "firstname", "first"}),
    "middle_name": frozenset({"middlename", "middle"}),
    "date_of_birth": frozenset({"dateofbirth", "birthdate", "dob"}),
    "administrative_sex": frozenset({"administrativesex", "gender", "sex"}),
    "postal_code": frozenset({"postalcode", "zip", "zipcode"}),
    "city": frozenset({"city"}),
    "phone_number": frozenset({"phonenumber", "phone", "telephone"}),
    "facility_ref": frozenset({"facilityref", "facilityid", "siteid", "site", "id"}),
    "facility_name": frozenset({"facilityname", "sitename", "name"}),
    "facility_type": frozenset({"facilitytype", "kind", "type"}),
    "licensed_on": frozenset({"licensedon", "licensedate", "licensed"}),
}

_DOCUMENT_KEYS = frozenset(
    {"profile_id", "profile_version", "fields", "ignored_columns"}
)
_FIELD_KEYS = frozenset(
    {
        "destination_field",
        "source_column",
        "absent",
        "date_format",
        "codes_reviewed",
        "code_values",
    }
)
_CODE_KEYS = frozenset({"source_value", "destination_value"})


class MappingRejected(Exception):
    def __init__(self, errors: tuple[str, ...]) -> None:
        self.errors = errors
        self.message = " ".join(errors)
        super().__init__(self.message)


@dataclass(frozen=True)
class CodeValue:
    source_value: str
    destination_value: str


@dataclass(frozen=True)
class FieldBinding:
    destination_field: str
    source_column: str | None
    absent: bool
    date_format: str | None
    codes_reviewed: bool
    code_values: tuple[CodeValue, ...]


@dataclass(frozen=True)
class ValidatedMapping:
    profile_id: str
    profile_version: str
    fields: tuple[FieldBinding, ...]
    ignored_columns: tuple[str, ...]
    headers: tuple[str, ...]
    original_headers: tuple[str, ...]

    def binding(self, destination_field: str) -> FieldBinding:
        for field in self.fields:
            if field.destination_field == destination_field:
                return field
        raise KeyError(destination_field)

    def to_document(self) -> dict[str, object]:
        """Canonical mapping content stored with the run."""
        return {
            "profile_id": self.profile_id,
            "profile_version": self.profile_version,
            "fields": [
                {
                    "destination_field": field.destination_field,
                    "source_column": field.source_column,
                    "absent": field.absent,
                    "date_format": field.date_format,
                    "codes_reviewed": field.codes_reviewed,
                    "code_values": [
                        {
                            "source_value": item.source_value,
                            "destination_value": item.destination_value,
                        }
                        for item in field.code_values
                    ],
                }
                for field in self.fields
            ],
            "ignored_columns": list(self.ignored_columns),
        }


@dataclass(frozen=True)
class MappingValidation:
    accepted: bool
    errors: tuple[str, ...]
    mapping: ValidatedMapping | None


@dataclass(frozen=True)
class MappingSuggestion:
    destination_field: str
    source_column: str
    reason: str


@dataclass(frozen=True)
class CodeInventory:
    source_column: str
    values: tuple[str, ...]
    distinct_count: int
    truncated: bool


@dataclass(frozen=True)
class DestinationFieldInfo:
    name: str
    required: bool
    business_key: bool
    type_name: str
    max_length: int | None
    allowed_values: tuple[str, ...] | None
    operation: str


def suggest_mappings(
    headers: Sequence[str], profile: ProfileDefinition
) -> tuple[MappingSuggestion, ...]:
    """Return unconfirmed name suggestions. Nothing here is a mapping."""
    aliases = {
        field.name: _ALIASES.get(field.name, frozenset()) | {_normalize(field.name)}
        for field in profile.source_fields
    }
    candidates: dict[str, list[str]] = {field.name: [] for field in profile.source_fields}
    header_fields: dict[str, list[str]] = {header: [] for header in headers}
    for header in headers:
        token = _normalize(header)
        if token == "":
            continue
        for field in profile.source_fields:
            if token in aliases[field.name]:
                candidates[field.name].append(header)
                header_fields[header].append(field.name)
    suggestions: list[MappingSuggestion] = []
    for field in profile.source_fields:
        matches = candidates[field.name]
        if len(matches) != 1:
            continue
        header = matches[0]
        if len(header_fields[header]) != 1:
            continue
        suggestions.append(
            MappingSuggestion(
                destination_field=field.name,
                source_column=header,
                reason=(
                    f"The column name '{header}' corresponds to {field.name}. "
                    "Confirm it before it is used. This suggestion is not applied "
                    "on its own."
                ),
            )
        )
    return tuple(suggestions)


def code_inventory(
    records: Sequence[SourceRecord], headers: Sequence[str]
) -> tuple[CodeInventory, ...]:
    """Distinct trimmed non-empty values, in sorted order, capped per column."""
    inventories: list[CodeInventory] = []
    for index, header in enumerate(headers):
        distinct: set[str] = set()
        for record in records:
            text = record.values[index].value.strip()
            if text != "":
                distinct.add(text)
        ordered = tuple(sorted(distinct))
        inventories.append(
            CodeInventory(
                source_column=header,
                values=ordered[:CODE_VALUE_LIMIT],
                distinct_count=len(ordered),
                truncated=len(ordered) > CODE_VALUE_LIMIT,
            )
        )
    return tuple(inventories)


def destination_fields(profile: ProfileDefinition) -> tuple[DestinationFieldInfo, ...]:
    operations = {rule.field: _operation_name(rule) for rule in profile.transformation}
    return tuple(
        DestinationFieldInfo(
            name=field.name,
            required=field.required,
            business_key=field.name == profile.key_field,
            type_name=field.type_name,
            max_length=field.max_length,
            allowed_values=field.allowed_values,
            operation=operations[field.name],
        )
        for field in profile.target_fields
    )


def validate_mapping(
    document: object,
    headers: Sequence[str],
    original_headers: Sequence[str],
    profile: ProfileDefinition,
) -> MappingValidation:
    """Validate one mapping. An accepted result is in canonical field order."""
    header_tuple = tuple(headers)
    original_tuple = tuple(original_headers)
    if len(header_tuple) != len(original_tuple):
        raise ValueError("original headers must align with stripped headers")
    errors, bindings, ignored = _interpret(document, header_tuple, profile)
    if errors:
        return MappingValidation(False, tuple(errors), None)
    mapping = ValidatedMapping(
        profile_id=profile.id,
        profile_version=profile.version,
        fields=tuple(bindings),
        ignored_columns=tuple(ignored),
        headers=header_tuple,
        original_headers=original_tuple,
    )
    return MappingValidation(True, (), mapping)


def require_mapping(
    document: object,
    headers: Sequence[str],
    original_headers: Sequence[str],
    profile: ProfileDefinition,
) -> ValidatedMapping:
    result = validate_mapping(document, headers, original_headers, profile)
    if result.mapping is None:
        raise MappingRejected(result.errors)
    return result.mapping


def project_records(
    records: Sequence[SourceRecord], mapping: ValidatedMapping
) -> tuple[SourceRecord, ...]:
    """Copy each source record onto the destination field names.

    Record numbers and source lines stay the same. A mapped date is replaced
    with YYYY-MM-DD only when the selected format accepts it. Anything else
    keeps the raw text, unless that raw text is already YYYY-MM-DD while a
    different format was selected: that value is marked invalid in memory so
    readiness does not treat the wrong format as a success. The stored source
    row is not this projected record.
    """
    projected: list[SourceRecord] = []
    for record in records:
        values: list[SourceValue] = []
        for index, binding in enumerate(mapping.fields):
            if binding.absent or binding.source_column is None:
                raw = ""
            else:
                raw = record.field(binding.source_column)
                if binding.date_format is not None:
                    raw = _project_date(raw, binding.date_format)
            values.append(
                SourceValue(
                    name=binding.destination_field,
                    value=raw,
                    column_index=index,
                )
            )
        projected.append(
            SourceRecord(
                record_number=record.record_number,
                source_line=record.source_line,
                values=tuple(values),
            )
        )
    return tuple(projected)


def transformation_rules(
    profile: ProfileDefinition, mapping: ValidatedMapping
) -> tuple[FieldRule, ...]:
    """Profile rules, with each coded field limited to its reviewed entries."""
    rules: list[FieldRule] = []
    for rule in profile.transformation:
        if isinstance(rule, MapRule):
            binding = mapping.binding(rule.field)
            rules.append(
                MapRule(
                    field=rule.field,
                    entries=tuple(
                        MapEntry(
                            source=item.source_value,
                            target=item.destination_value,
                        )
                        for item in binding.code_values
                    ),
                )
            )
        else:
            rules.append(rule)
    return tuple(rules)


def annotate_issues(
    issues: Sequence[ReadinessIssueDraft | TransformationIssueDraft],
    raw_records: Sequence[SourceRecord],
    mapping: ValidatedMapping,
) -> tuple[ReadinessIssueDraft | TransformationIssueDraft, ...]:
    """Add the source column and restore a raw date that failed its format."""
    raw_by_number = {record.record_number: record for record in raw_records}
    annotated = []
    for issue in issues:
        binding = mapping.binding(issue.field)
        source_value = issue.source_value
        raw_present = ""
        if not binding.absent and binding.source_column is not None:
            raw_present = raw_by_number[issue.record_number].field(binding.source_column)
            if binding.date_format is not None:
                source_value = raw_present
        note = _provenance_note(mapping, binding, raw_present)
        annotated.append(
            replace(issue, explanation=issue.explanation + note, source_value=source_value)
        )
    return tuple(annotated)


def _interpret(
    document: object,
    headers: tuple[str, ...],
    profile: ProfileDefinition,
) -> tuple[list[str], list[FieldBinding], list[str]]:
    if not isinstance(document, dict):
        return (["The column mapping must be an object."], [], [])
    unknown = sorted(set(document) - _DOCUMENT_KEYS)
    missing = [key for key in ("profile_id", "profile_version", "fields", "ignored_columns") if key not in document]
    if unknown or missing:
        errors: list[str] = []
        if missing:
            errors.append(
                "The column mapping is missing " + ", ".join(missing) + "."
            )
        if unknown:
            errors.append(
                "The column mapping has unsupported properties: "
                + ", ".join(unknown)
                + "."
            )
        return (errors, [], [])
    errors: list[str] = []
    if document["profile_id"] != profile.id or document["profile_version"] != profile.version:
        errors.append(
            "The column mapping must use profile "
            f"{profile.id} version {profile.version}."
        )
    rows = document["fields"]
    ignored_value = document["ignored_columns"]
    if not isinstance(rows, list) or not isinstance(ignored_value, list):
        errors.append("Mapping fields and ignored columns must be lists.")
        return (errors, [], [])
    if not all(isinstance(item, str) for item in ignored_value):
        errors.append("Each ignored column must be a source column name.")
        return (errors, [], [])

    info = {field.name: field for field in destination_fields(profile)}
    header_set = set(headers)
    seen_fields: set[str] = set()
    seen_columns: dict[str, str] = {}
    bindings: list[FieldBinding] = []
    declared: dict[str, FieldBinding] = {}
    for index, row in enumerate(rows, start=1):
        name, binding, row_errors = _field_row(row, index, info, header_set)
        errors.extend(row_errors)
        if name is None:
            continue
        if name in seen_fields:
            errors.append(f"{name} is listed more than once.")
            continue
        seen_fields.add(name)
        if binding is None:
            continue
        if binding.source_column is not None:
            previous = seen_columns.get(binding.source_column)
            if previous is not None:
                errors.append(
                    f"Source column '{binding.source_column}' is mapped to both "
                    f"{previous} and {binding.destination_field}."
                )
            else:
                seen_columns[binding.source_column] = binding.destination_field
        declared[name] = binding

    for field in destination_fields(profile):
        if field.name not in seen_fields:
            errors.append(f"{field.name} is not included in the column mapping.")
            continue
        binding = declared.get(field.name)
        if binding is not None:
            bindings.append(binding)

    ignored_seen: set[str] = set()
    ignored: list[str] = []
    for name in ignored_value:
        if name in ignored_seen:
            errors.append(f"Ignored column '{name}' is listed more than once.")
            continue
        ignored_seen.add(name)
        if name not in header_set:
            errors.append(f"Ignored column '{name}' is not a source column.")
            continue
        if name in seen_columns:
            errors.append(
                f"Source column '{name}' cannot be ignored because it is mapped "
                f"to {seen_columns[name]}."
            )
            continue
        ignored.append(name)
    ignored.sort(key=lambda name: headers.index(name))

    accounted = set(seen_columns) | set(ignored)
    missing_headers = [name for name in headers if name not in accounted]
    if missing_headers:
        shown = ", ".join(f"'{name}'" for name in missing_headers[:8])
        extra = len(missing_headers) - min(len(missing_headers), 8)
        suffix = f" and {extra} more" if extra else ""
        errors.append(
            "Every source column must be mapped or explicitly ignored. "
            f"Still undecided: {shown}{suffix}."
        )
    return (errors, bindings, ignored)


def _field_row(
    row: object,
    index: int,
    info: dict[str, DestinationFieldInfo],
    headers: set[str],
) -> tuple[str | None, FieldBinding | None, list[str]]:
    label = f"Mapping field {index}"
    if not isinstance(row, dict):
        return (None, None, [f"{label} must be an object."])
    unknown = sorted(set(row) - _FIELD_KEYS)
    missing = [key for key in sorted(_FIELD_KEYS) if key not in row]
    if unknown or missing:
        errors = []
        if missing:
            errors.append(f"{label} is missing " + ", ".join(missing) + ".")
        if unknown:
            errors.append(
                f"{label} has unsupported properties: " + ", ".join(unknown) + "."
            )
        return (None, None, errors)
    name = row["destination_field"]
    if not isinstance(name, str) or name not in info:
        return (None, None, [f"{label} does not name a destination field."])
    field = info[name]
    errors: list[str] = []
    source_column = row["source_column"]
    absent = row["absent"]
    date_format = row["date_format"]
    codes_reviewed = row["codes_reviewed"]
    code_values = row["code_values"]
    if not isinstance(absent, bool) or not isinstance(codes_reviewed, bool):
        return (name, None, [f"{name} must state absent and codes_reviewed as true or false."])
    if source_column is not None and not isinstance(source_column, str):
        return (name, None, [f"{name} source_column must be a column name or null."])
    if date_format is not None and not isinstance(date_format, str):
        return (name, None, [f"{name} date_format must be a format name or null."])
    if not isinstance(code_values, list):
        return (name, None, [f"{name} code_values must be a list."])

    if absent:
        if source_column is not None or date_format is not None or codes_reviewed or code_values:
            errors.append(
                f"{name} is marked absent, so it cannot name a source column, "
                "a date format, or code values."
            )
        if field.required or field.business_key:
            role = "the business key" if field.business_key else "required"
            errors.append(
                f"{name} is {role} and must be mapped to a source column."
            )
        if errors:
            return (name, None, errors)
        return (
            name,
            FieldBinding(name, None, True, None, False, ()),
            [],
        )

    if source_column is None:
        if field.required or field.business_key:
            role = "the business key" if field.business_key else "required"
            errors.append(
                f"{name} is {role} and must be mapped to a source column."
            )
        else:
            errors.append(
                f"{name} is not mapped. Map a source column or mark this "
                "optional field absent."
            )
        return (name, None, errors)
    if source_column not in headers:
        errors.append(f"{name} is mapped to '{source_column}', which is not a source column.")

    if field.operation == "calendar_date":
        if date_format not in DATE_FORMATS:
            errors.append(
                f"{name} needs an explicit date format. Choose one of "
                + ", ".join(DATE_FORMATS)
                + "."
            )
    elif date_format is not None:
        errors.append(f"{name} does not use a date format.")

    parsed_codes, code_errors = _code_values(name, field, code_values, codes_reviewed)
    errors.extend(code_errors)
    if errors:
        return (name, None, errors)
    return (
        name,
        FieldBinding(
            destination_field=name,
            source_column=source_column,
            absent=False,
            date_format=date_format if field.operation == "calendar_date" else None,
            codes_reviewed=codes_reviewed if field.operation == "map" else False,
            code_values=parsed_codes,
        ),
        [],
    )


def _code_values(
    name: str,
    field: DestinationFieldInfo,
    rows: list[object],
    reviewed: bool,
) -> tuple[tuple[CodeValue, ...], list[str]]:
    if field.operation != "map":
        if reviewed or rows:
            return ((), [f"{name} does not use a code mapping."])
        return ((), [])
    if not reviewed:
        return (
            (),
            [
                f"{name} needs a reviewed code mapping. Confirm the review "
                "even when no source code is accepted."
            ],
        )
    if len(rows) > CODE_VALUE_LIMIT:
        return (
            (),
            [f"{name} has more than {CODE_VALUE_LIMIT} code mappings."],
        )
    allowed = set(field.allowed_values or ())
    errors: list[str] = []
    parsed: list[CodeValue] = []
    seen: set[str] = set()
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict) or set(row) != _CODE_KEYS:
            errors.append(
                f"{name} code mapping {index} must contain source_value and "
                "destination_value."
            )
            continue
        source = row["source_value"]
        target = row["destination_value"]
        if not isinstance(source, str) or not isinstance(target, str):
            errors.append(f"{name} code mapping {index} must use text values.")
            continue
        source = source.strip()
        if source == "" or len(source) > _CODE_VALUE_LENGTH or len(target) > _CODE_VALUE_LENGTH:
            errors.append(
                f"{name} code mapping {index} needs a non-empty source code "
                f"of at most {_CODE_VALUE_LENGTH} characters."
            )
            continue
        if source in seen:
            errors.append(f"{name} maps the source code '{source}' more than once.")
            continue
        if target not in allowed:
            listed = ", ".join(field.allowed_values or ())
            errors.append(
                f"{name} cannot store source code '{source}' as '{target}'. "
                f"Allowed values are {listed}."
            )
            continue
        seen.add(source)
        parsed.append(CodeValue(source, target))
    parsed.sort(key=lambda item: (item.source_value, item.destination_value))
    return (tuple(parsed), errors)


def accepted_calendar_date(raw: str, date_format: str) -> str | None:
    """Return YYYY-MM-DD when ``raw`` matches ``date_format`` exactly.

    Nothing is trimmed, padded, or rewritten. A value the format does not
    accept is None. Callers that must keep the raw text decide that themselves.
    """
    if date_format == DATE_REPRESENTATION:
        return raw if _is_iso_date(raw) else None
    if date_format not in _STRPTIME:
        return None
    return _convert_date(raw, date_format)


def _project_date(raw: str, date_format: str) -> str:
    if date_format == DATE_REPRESENTATION:
        return raw
    converted = _convert_date(raw, date_format)
    if converted is not None:
        return converted
    if _is_iso_date(raw):
        # Keep the failure out of the ISO readiness check. The issue text is
        # restored to this raw value before it is stored.
        return f" {raw}"
    return raw


def _convert_date(raw: str, date_format: str) -> str | None:
    pattern = _STRPTIME[date_format]
    try:
        parsed = datetime.strptime(raw, pattern)
    except ValueError:
        return None
    if parsed.strftime(pattern) != raw:
        return None
    return parsed.date().isoformat()


def _is_iso_date(value: str) -> bool:
    if _ISO_DAY.fullmatch(value) is None:
        return False
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return parsed.strftime("%Y-%m-%d") == value


def _provenance_note(
    mapping: ValidatedMapping, binding: FieldBinding, raw_value: str
) -> str:
    if binding.absent:
        return (
            f" Destination field {binding.destination_field} was explicitly absent: "
            "no source column was mapped to it. That is different from an empty "
            "value in a column that is present."
        )
    original = binding.source_column or ""
    for name, header in zip(mapping.headers, mapping.original_headers, strict=True):
        if name == binding.source_column:
            original = header
            break
    note = (
        f" Source column '{binding.source_column}' (header '{original}') "
        f"was mapped to {binding.destination_field}."
    )
    if binding.date_format is not None:
        note += (
            f" The selected date format was {binding.date_format}. "
            "A value that format does not accept was not rewritten."
        )
    if raw_value == "":
        note += " The source column is present and its raw value is empty."
    return note


def _operation_name(rule: FieldRule) -> str:
    if isinstance(rule, CopyRule):
        return "copy"
    if isinstance(rule, TrimRule):
        return "trim"
    if isinstance(rule, TransformationDateRule):
        return "calendar_date"
    if isinstance(rule, MapRule):
        return "map"
    raise ValueError(f"Unsupported transformation rule for '{rule}'.")


def _normalize(name: str) -> str:
    return _TOKEN.sub("", name.casefold())
