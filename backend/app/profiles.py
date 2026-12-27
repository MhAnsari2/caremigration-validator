"""Versioned, file-based target profiles.

A profile defines the source contract, the source-readiness parameters, the
transformation parameters, and the target contract. This module validates
that definition before anything uses it. It does not parse CSV, transform
records, or open a database.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path

from app.readiness import (
    CALENDAR_DATE_FORM,
    CALENDAR_DATE_PATTERN,
    RULE_COUNT,
    BusinessKeyRule,
    CalendarDateRule,
    ReadinessRules,
)
from app.destination_contracts import physical_destination
from app.target_format import CHECK_COUNT
from app.transform import (
    DATE_REPRESENTATION,
    CalendarDateRule as TransformationDateRule,
    CopyRule,
    MapEntry,
    MapRule,
    TrimRule,
)

PROFILE_DIR = Path(__file__).resolve().parent / "profile_data"
_FIELD_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
_TEXT_TYPES = frozenset({"text", "date"})


class ProfileDefinitionError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class SourceField:
    name: str


@dataclass(frozen=True)
class TargetField:
    name: str
    type_name: str
    required: bool
    max_length: int | None = None
    allowed_values: tuple[str, ...] | None = None


@dataclass(frozen=True)
class ProfileDefinition:
    id: str
    name: str
    version: str
    entity: str
    key_field: str
    input_contract: str
    output_contract: str
    readiness_check_count: int
    output_check_count: int
    source_fields: tuple[SourceField, ...]
    readiness: ReadinessRules
    transformation: tuple[CopyRule | TrimRule | TransformationDateRule | MapRule, ...]
    target_schema: str
    target_table: str
    target_fields: tuple[TargetField, ...]

    @property
    def source_field_names(self) -> tuple[str, ...]:
        return tuple(field.name for field in self.source_fields)


def load_profile_document(document: object, *, source_name: str) -> ProfileDefinition:
    """Validate one profile document. `source_name` is used in error text."""
    body = _object(document, source_name, "profile")
    _keys(
        body,
        source_name,
        "profile",
        required={
            "id",
            "name",
            "version",
            "entity",
            "key_field",
            "input_contract",
            "output_contract",
            "readiness_check_count",
            "output_check_count",
            "source_contract",
            "readiness",
            "transformation",
            "target_contract",
        },
    )
    source = _object(body["source_contract"], source_name, "source_contract")
    _keys(
        source,
        source_name,
        "source_contract",
        required={"format", "encoding", "fields"},
    )
    if source["format"] != "csv":
        raise ProfileDefinitionError(
            f"{source_name}: source_contract format must be csv."
        )
    if source["encoding"] != "utf-8":
        raise ProfileDefinitionError(
            f"{source_name}: source_contract encoding must be utf-8."
        )
    source_fields = _source_fields(source["fields"], source_name)
    source_names = {field.name for field in source_fields}
    key_field = _token(body["key_field"], source_name, "key_field")
    readiness = _readiness_rules(
        body["readiness"], source_name, source_names, key_field
    )
    readiness_check_count = _count(
        body["readiness_check_count"], source_name, "readiness_check_count"
    )
    if readiness_check_count != RULE_COUNT:
        raise ProfileDefinitionError(
            f"{source_name}: readiness_check_count must be {RULE_COUNT}."
        )
    target = _object(body["target_contract"], source_name, "target_contract")
    _keys(
        target,
        source_name,
        "target_contract",
        required={"schema", "table", "fields"},
    )
    schema = _token(target["schema"], source_name, "target_contract schema")
    if schema != "target":
        raise ProfileDefinitionError(
            f"{source_name}: target_contract schema must be target."
        )
    table = _token(target["table"], source_name, "target_contract table")
    target_fields = _target_fields(target["fields"], source_name)
    target_by_name = {field.name: field for field in target_fields}
    transformation = _transformation_rules(
        body["transformation"],
        source_name,
        target_fields,
        key_field,
        source_names,
    )
    if key_field not in source_names or key_field not in target_by_name:
        raise ProfileDefinitionError(
            f"{source_name}: key_field '{key_field}' must be in both contracts."
        )
    if not target_by_name[key_field].required:
        raise ProfileDefinitionError(
            f"{source_name}: key_field '{key_field}' must be required on the target."
        )
    _require_physical_table(table, key_field, target_fields, source_name)
    return ProfileDefinition(
        id=_plain(body["id"], source_name, "id"),
        name=_plain(body["name"], source_name, "name"),
        version=_plain(body["version"], source_name, "version"),
        entity=_plain(body["entity"], source_name, "entity"),
        key_field=key_field,
        input_contract=_plain(body["input_contract"], source_name, "input_contract"),
        output_contract=_plain(body["output_contract"], source_name, "output_contract"),
        readiness_check_count=readiness_check_count,
        output_check_count=_output_check_count(
            body["output_check_count"], source_name
        ),
        source_fields=source_fields,
        readiness=readiness,
        transformation=transformation,
        target_schema=schema,
        target_table=table,
        target_fields=target_fields,
    )


def load_registry(directory: Path) -> tuple[ProfileDefinition, ...]:
    """Load every JSON profile in `directory`. Refuse the set if any file is invalid."""
    paths = sorted(path for path in directory.glob("*.json") if path.is_file())
    if not paths:
        raise ProfileDefinitionError(f"No profile files in {directory.name or directory}.")
    loaded: list[ProfileDefinition] = []
    for path in paths:
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except UnicodeDecodeError as error:
            raise ProfileDefinitionError(
                f"{path.name} is not valid UTF-8."
            ) from error
        except json.JSONDecodeError as error:
            raise ProfileDefinitionError(
                f"{path.name} is not valid JSON ({error.msg})."
            ) from error
        loaded.append(load_profile_document(document, source_name=path.name))
    ids = [profile.id for profile in loaded]
    if len(ids) != len(set(ids)):
        raise ProfileDefinitionError("Profile ids must be unique.")
    tables = [profile.target_table for profile in loaded]
    if len(tables) != len(set(tables)):
        raise ProfileDefinitionError(
            "Each pre-provisioned destination table belongs to one profile."
        )
    return tuple(loaded)


_shipped: tuple[ProfileDefinition, ...] | None = None


def shipped_profiles() -> tuple[ProfileDefinition, ...]:
    """The profiles shipped with the application. Loaded once, after validation."""
    global _shipped
    if _shipped is None:
        _shipped = load_registry(PROFILE_DIR)
    return _shipped


def find_profile(profile_id: str) -> ProfileDefinition | None:
    for profile in shipped_profiles():
        if profile.id == profile_id:
            return profile
    return None


def patient_profile() -> ProfileDefinition:
    """The shipped patient-demographics contract. Lookup is by id, not file order."""
    profile = find_profile("profile-patient-v1")
    if profile is None:
        raise ProfileDefinitionError("profile-patient-v1 is not available.")
    return profile


def _require_physical_table(
    table: str,
    key_field: str,
    fields: tuple[TargetField, ...],
    source_name: str,
) -> None:
    """Refuse a contract that is not one of the pre-provisioned destination tables."""
    physical = physical_destination(table)
    if physical is None:
        raise ProfileDefinitionError(
            f"{source_name}: target table '{table}' is not a pre-provisioned destination."
        )
    if key_field != physical.key_field:
        raise ProfileDefinitionError(
            f"{source_name}: key_field '{key_field}' does not match "
            f"target.{table}.{physical.key_field}."
        )
    expected = tuple(
        (
            field.name,
            field.type_name,
            field.required,
            field.max_length,
            field.allowed_values,
        )
        for field in physical.fields
    )
    actual = tuple(
        (
            field.name,
            field.type_name,
            field.required,
            field.max_length,
            field.allowed_values,
        )
        for field in fields
    )
    if actual != expected:
        raise ProfileDefinitionError(
            f"{source_name}: target_contract fields do not match the "
            f"pre-provisioned table target.{table}."
        )


def _source_fields(value: object, source_name: str) -> tuple[SourceField, ...]:
    rows = _array(value, source_name, "source_contract.fields")
    fields: list[SourceField] = []
    seen: set[str] = set()
    for index, row in enumerate(rows, start=1):
        body = _object(row, source_name, f"source field {index}")
        _keys(body, source_name, f"source field {index}", required={"name"})
        name = _token(body["name"], source_name, f"source field {index}")
        if name in seen:
            raise ProfileDefinitionError(
                f"{source_name}: source field '{name}' is duplicated."
            )
        seen.add(name)
        fields.append(SourceField(name=name))
    return tuple(fields)


def _readiness_rules(
    value: object, source_name: str, source_names: set[str], key_field: str
) -> ReadinessRules:
    """Read the fixed readiness parameters. Unknown format names are refused."""
    body = _object(value, source_name, "readiness")
    _keys(
        body,
        source_name,
        "readiness",
        required={"required_fields", "business_key", "source_formats"},
    )
    required_fields = _field_name_list(
        body["required_fields"],
        source_name,
        "readiness.required_fields",
        source_names,
    )
    if key_field in required_fields:
        raise ProfileDefinitionError(
            f"{source_name}: readiness.required_fields must not include the "
            f"business key '{key_field}'. Key validity is a separate check."
        )
    business = _object(body["business_key"], source_name, "readiness.business_key")
    _keys(
        business,
        source_name,
        "readiness.business_key",
        required={"field", "pattern", "max_length"},
    )
    business_field = _token(
        business["field"], source_name, "readiness.business_key field"
    )
    if business_field != key_field:
        raise ProfileDefinitionError(
            f"{source_name}: readiness.business_key field must be '{key_field}'."
        )
    if business_field not in source_names:
        raise ProfileDefinitionError(
            f"{source_name}: readiness.business_key field '{business_field}' "
            "is not a source field."
        )
    pattern = _plain(business["pattern"], source_name, "readiness.business_key pattern")
    if len(pattern) > 200:
        raise ProfileDefinitionError(
            f"{source_name}: readiness.business_key pattern is too long."
        )
    try:
        compiled = re.compile(pattern)
    except re.error as error:
        raise ProfileDefinitionError(
            f"{source_name}: readiness.business_key pattern is not a valid "
            f"regular expression ({error})."
        ) from error
    if compiled.fullmatch("") is not None:
        raise ProfileDefinitionError(
            f"{source_name}: readiness.business_key pattern must not match an empty value."
        )
    max_length = business["max_length"]
    if (
        isinstance(max_length, bool)
        or not isinstance(max_length, int)
        or not 1 <= max_length <= 512
    ):
        raise ProfileDefinitionError(
            f"{source_name}: readiness.business_key max_length must be an integer from 1 to 512."
        )
    calendar_dates = _calendar_dates(
        body["source_formats"], source_name, source_names, key_field
    )
    return ReadinessRules(
        required_fields=required_fields,
        business_key=BusinessKeyRule(
            field=business_field, pattern=pattern, max_length=max_length
        ),
        calendar_dates=calendar_dates,
    )


def _field_name_list(
    value: object, source_name: str, label: str, source_names: set[str]
) -> tuple[str, ...]:
    rows = _array(value, source_name, label)
    names: list[str] = []
    for index, row in enumerate(rows, start=1):
        name = _token(row, source_name, f"{label} item {index}")
        if name not in source_names:
            raise ProfileDefinitionError(
                f"{source_name}: {label} names unknown source field '{name}'."
            )
        if name in names:
            raise ProfileDefinitionError(
                f"{source_name}: {label} repeats '{name}'."
            )
        names.append(name)
    return tuple(names)


def _calendar_dates(
    value: object, source_name: str, source_names: set[str], key_field: str
) -> tuple[CalendarDateRule, ...]:
    rows = _array(value, source_name, "readiness.source_formats")
    rules: list[CalendarDateRule] = []
    seen: set[str] = set()
    for index, row in enumerate(rows, start=1):
        label = f"readiness.source_formats item {index}"
        body = _object(row, source_name, label)
        _keys(body, source_name, label, required={"field", "form", "pattern"})
        field = _token(body["field"], source_name, f"{label} field")
        if field not in source_names:
            raise ProfileDefinitionError(
                f"{source_name}: {label} names unknown source field '{field}'."
            )
        if field == key_field:
            raise ProfileDefinitionError(
                f"{source_name}: {label} must not format the business key."
            )
        if field in seen:
            raise ProfileDefinitionError(
                f"{source_name}: {label} repeats '{field}'."
            )
        seen.add(field)
        form = body["form"]
        pattern = body["pattern"]
        if form != CALENDAR_DATE_FORM or pattern != CALENDAR_DATE_PATTERN:
            raise ProfileDefinitionError(
                f"{source_name}: {label} must use form {CALENDAR_DATE_FORM} "
                f"and pattern {CALENDAR_DATE_PATTERN}."
            )
        rules.append(CalendarDateRule(field=field, pattern=pattern))
    return tuple(rules)


def _output_check_count(value: object, source_name: str) -> int:
    count = _count(value, source_name, "output_check_count")
    if count != CHECK_COUNT:
        raise ProfileDefinitionError(
            f"{source_name}: output_check_count must be {CHECK_COUNT}."
        )
    return count


def _transformation_rules(
    value: object,
    source_name: str,
    target_fields: tuple[TargetField, ...],
    key_field: str,
    source_names: set[str],
) -> tuple[CopyRule | TrimRule | TransformationDateRule | MapRule, ...]:
    """Read the fixed transformation operations. Unknown operations are refused."""
    body = _object(value, source_name, "transformation")
    _keys(body, source_name, "transformation", required={"fields"})
    rows = _array(body["fields"], source_name, "transformation.fields")
    expected = [field.name for field in target_fields]
    if [row.get("name") if isinstance(row, dict) else None for row in rows] != expected:
        raise ProfileDefinitionError(
            f"{source_name}: transformation.fields must list every target field "
            "once, in target-contract order."
        )
    by_name = {field.name: field for field in target_fields}
    rules: list[CopyRule | TrimRule | TransformationDateRule | MapRule] = []
    for index, row in enumerate(rows):
        label = f"transformation field {index + 1}"
        item = _object(row, source_name, label)
        operation = item.get("operation")
        name = expected[index]
        target = by_name[name]
        if name not in source_names:
            raise ProfileDefinitionError(
                f"{source_name}: {label} names unknown source field '{name}'."
            )
        if operation == "copy":
            _keys(item, source_name, label, required={"name", "operation"})
            if name != key_field:
                raise ProfileDefinitionError(
                    f"{source_name}: {label} can copy only the business key."
                )
            rules.append(CopyRule(field=name))
        elif operation == "trim":
            _keys(item, source_name, label, required={"name", "operation"})
            if target.type_name != "text":
                raise ProfileDefinitionError(
                    f"{source_name}: {label} can trim only a text field."
                )
            rules.append(TrimRule(field=name))
        elif operation == "calendar_date":
            _keys(
                item,
                source_name,
                label,
                required={"name", "operation", "representation"},
            )
            if target.type_name != "date":
                raise ProfileDefinitionError(
                    f"{source_name}: {label} can format only a date field."
                )
            representation = item["representation"]
            if representation != DATE_REPRESENTATION:
                raise ProfileDefinitionError(
                    f"{source_name}: {label} representation must be {DATE_REPRESENTATION}."
                )
            rules.append(
                TransformationDateRule(field=name, representation=representation)
            )
        elif operation == "map":
            _keys(item, source_name, label, required={"name", "operation", "entries"})
            if target.type_name != "text":
                raise ProfileDefinitionError(
                    f"{source_name}: {label} can map only a text field."
                )
            rules.append(MapRule(field=name, entries=_map_entries(item["entries"], source_name, name, target)))
        else:
            raise ProfileDefinitionError(
                f"{source_name}: {label} has an unknown operation."
            )
    if not any(isinstance(rule, CopyRule) and rule.field == key_field for rule in rules):
        raise ProfileDefinitionError(
            f"{source_name}: transformation must copy the business key '{key_field}'."
        )
    return tuple(rules)


def _map_entries(
    value: object, source_name: str, field_name: str, target: TargetField
) -> tuple[MapEntry, ...]:
    rows = _array(value, source_name, f"transformation field '{field_name}' entries")
    entries: list[MapEntry] = []
    seen: set[str] = set()
    for index, row in enumerate(rows, start=1):
        label = f"transformation field '{field_name}' entry {index}"
        body = _object(row, source_name, label)
        _keys(body, source_name, label, required={"from", "to"})
        source = _plain(body["from"], source_name, f"{label} from")
        mapped = _plain(body["to"], source_name, f"{label} to")
        if source != source.strip() or mapped != mapped.strip():
            raise ProfileDefinitionError(
                f"{source_name}: {label} must not include surrounding spaces."
            )
        if source in seen:
            raise ProfileDefinitionError(
                f"{source_name}: {label} repeats source code '{source}'."
            )
        seen.add(source)
        if target.allowed_values is not None and mapped not in target.allowed_values:
            raise ProfileDefinitionError(
                f"{source_name}: {label} maps to '{mapped}', which is not an "
                f"allowed target value."
            )
        entries.append(MapEntry(source=source, target=mapped))
    return tuple(entries)


def _target_fields(value: object, source_name: str) -> tuple[TargetField, ...]:
    rows = _array(value, source_name, "target_contract.fields")
    fields: list[TargetField] = []
    seen: set[str] = set()
    for index, row in enumerate(rows, start=1):
        label = f"target field {index}"
        body = _object(row, source_name, label)
        _keys(
            body,
            source_name,
            label,
            required={"name", "type", "required"},
            optional={"max_length", "allowed_values"},
        )
        name = _token(body["name"], source_name, label)
        if name in seen:
            raise ProfileDefinitionError(
                f"{source_name}: target field '{name}' is duplicated."
            )
        seen.add(name)
        type_name = body["type"]
        if type_name not in _TEXT_TYPES:
            raise ProfileDefinitionError(
                f"{source_name}: target field '{name}' has an unknown type."
            )
        required = body["required"]
        if not isinstance(required, bool):
            raise ProfileDefinitionError(
                f"{source_name}: target field '{name}' required must be true or false."
            )
        max_length = _max_length(body.get("max_length", None), source_name, name, type_name)
        allowed = _allowed_values(
            body.get("allowed_values", None), source_name, name, type_name
        )
        fields.append(
            TargetField(
                name=name,
                type_name=type_name,
                required=required,
                max_length=max_length,
                allowed_values=allowed,
            )
        )
    return tuple(fields)


def _max_length(
    value: object, source_name: str, name: str, type_name: str
) -> int | None:
    if value is None:
        return None
    if type_name != "text":
        raise ProfileDefinitionError(
            f"{source_name}: target field '{name}' cannot set max_length."
        )
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ProfileDefinitionError(
            f"{source_name}: target field '{name}' max_length must be a positive integer."
        )
    return value


def _allowed_values(
    value: object, source_name: str, name: str, type_name: str
) -> tuple[str, ...] | None:
    if value is None:
        return None
    if type_name != "text":
        raise ProfileDefinitionError(
            f"{source_name}: target field '{name}' cannot set allowed_values."
        )
    rows = _array(value, source_name, f"target field '{name}' allowed_values")
    allowed: list[str] = []
    for item in rows:
        if not isinstance(item, str) or item == "" or item != item.strip():
            raise ProfileDefinitionError(
                f"{source_name}: target field '{name}' has an empty allowed value."
            )
        if item in allowed:
            raise ProfileDefinitionError(
                f"{source_name}: target field '{name}' repeats allowed value '{item}'."
            )
        allowed.append(item)
    return tuple(allowed)


def _object(value: object, source_name: str, label: str) -> dict:
    if not isinstance(value, dict):
        raise ProfileDefinitionError(f"{source_name}: {label} must be an object.")
    return value


def _array(value: object, source_name: str, label: str) -> list:
    if not isinstance(value, list) or not value:
        raise ProfileDefinitionError(
            f"{source_name}: {label} must be a non-empty list."
        )
    return value


def _keys(
    body: dict,
    source_name: str,
    label: str,
    *,
    required: set[str],
    optional: set[str] | None = None,
) -> None:
    allowed = required | (optional or set())
    unknown = sorted(set(body) - allowed)
    missing = sorted(required - set(body))
    if unknown:
        raise ProfileDefinitionError(
            f"{source_name}: {label} has unknown fields: {', '.join(unknown)}."
        )
    if missing:
        raise ProfileDefinitionError(
            f"{source_name}: {label} is missing {', '.join(missing)}."
        )


def _plain(value: object, source_name: str, label: str) -> str:
    if not isinstance(value, str) or value == "" or value != value.strip():
        raise ProfileDefinitionError(
            f"{source_name}: {label} must be a non-empty string."
        )
    return value


def _token(value: object, source_name: str, label: str) -> str:
    text = _plain(value, source_name, label)
    if _FIELD_NAME.fullmatch(text) is None:
        raise ProfileDefinitionError(
            f"{source_name}: {label} must be a lowercase identifier."
        )
    return text


def _count(value: object, source_name: str, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ProfileDefinitionError(
            f"{source_name}: {label} must be a non-negative integer."
        )
    return value
