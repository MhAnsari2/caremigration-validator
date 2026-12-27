"""Named migration-configuration documents.

A configuration revision freezes the destination profile, the source columns
it requires, and the reviewed mapping. This module builds that canonical
document, its SHA-256, header compatibility, and the difference between two
revisions. Mapping rules are validated by ``app.mapping``. Nothing here parses
CSV, opens a database, or calls an LLM.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.discovery import MAX_DISCOVERY_COLUMNS
from app.ingestion import IngestionRejected, discovery_header_names
from app.mapping import validate_mapping
from app.profiles import ProfileDefinition

NAME_LIMIT = 120

_ASPECTS = (
    "source_column",
    "absent",
    "date_format",
    "codes_reviewed",
    "code_values",
)


class ConfigurationRejected(Exception):
    def __init__(self, errors: tuple[str, ...]) -> None:
        self.errors = errors
        self.message = " ".join(errors)
        super().__init__(self.message)


@dataclass(frozen=True)
class PreparedConfiguration:
    name: str
    profile_id: str
    profile_version: str
    headers: tuple[str, ...]
    original_headers: tuple[str, ...]
    mapping_document: dict[str, object]
    canonical_json: str
    content_hash: str


@dataclass(frozen=True)
class HeaderCompatibility:
    compatible: bool
    missing_columns: tuple[str, ...]
    unexpected_columns: tuple[str, ...]


@dataclass(frozen=True)
class FieldChange:
    destination_field: str
    aspect: str
    previous: str
    current: str


@dataclass(frozen=True)
class RevisionDifference:
    previous_revision_id: str | None
    name_changed: bool
    content_changed: bool
    headers_added: tuple[str, ...]
    headers_removed: tuple[str, ...]
    header_order_changed: bool
    original_headers_changed: bool
    ignored_added: tuple[str, ...]
    ignored_removed: tuple[str, ...]
    field_changes: tuple[FieldChange, ...]


@dataclass(frozen=True)
class RevisionSnapshot:
    """The comparable parts of one stored revision."""

    revision_id: str
    name: str
    content_hash: str
    headers: tuple[str, ...]
    original_headers: tuple[str, ...]
    mapping_document: Mapping[str, object]


def prepare_configuration(
    *,
    name: object,
    column_mapping: object,
    source_headers: object,
    original_headers: object,
    profile: ProfileDefinition,
) -> PreparedConfiguration:
    """Validate a configuration against one header list. Rejects are collected."""
    errors: list[str] = []
    cleaned, name_error = _clean_name(name)
    if name_error is not None:
        errors.append(name_error)
    headers, header_errors = _header_list(source_headers, "Source headers")
    original, original_errors = _header_list(original_headers, "Original headers")
    errors.extend(header_errors)
    errors.extend(original_errors)
    if original is not None:
        try:
            discovered = discovery_header_names(
                original, max_columns=MAX_DISCOVERY_COLUMNS
            )
        except IngestionRejected as error:
            errors.append(error.message)
            headers = None
        else:
            if headers is not None and headers != discovered:
                errors.append(
                    "Each original header must match its stripped name once surrounding spaces are removed."
                )
                headers = None
    if headers is None or original is None or cleaned is None:
        raise ConfigurationRejected(tuple(errors))
    validation = validate_mapping(column_mapping, headers, original, profile)
    if not validation.accepted or validation.mapping is None:
        errors.extend(validation.errors)
        raise ConfigurationRejected(tuple(errors))
    mapping_document = validation.mapping.to_document()
    canonical = canonical_configuration_json(
        profile_id=validation.mapping.profile_id,
        profile_version=validation.mapping.profile_version,
        headers=headers,
        original_headers=original,
        fields=mapping_document["fields"],
        ignored_columns=mapping_document["ignored_columns"],
    )
    return PreparedConfiguration(
        name=cleaned,
        profile_id=validation.mapping.profile_id,
        profile_version=validation.mapping.profile_version,
        headers=headers,
        original_headers=original,
        mapping_document=mapping_document,
        canonical_json=canonical,
        content_hash=content_hash(canonical),
    )


def canonical_configuration_json(
    *,
    profile_id: str,
    profile_version: str,
    headers: Sequence[str],
    original_headers: Sequence[str],
    fields: object,
    ignored_columns: object,
) -> str:
    """JSON with sorted object keys. List order is the order already validated."""
    document = {
        "fields": fields,
        "ignored_columns": ignored_columns,
        "profile_id": profile_id,
        "profile_version": profile_version,
        "source_requirements": {
            "headers": list(headers),
            "original_headers": list(original_headers),
        },
    }
    return json.dumps(
        document, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    )


def content_hash(canonical_json: str) -> str:
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


def same_mapping_document(left: Mapping[str, object], right: Mapping[str, object]) -> bool:
    """True when two mappings match, ignoring ignored-column order."""
    return _canonical_mapping(left) == _canonical_mapping(right)


def assess_compatibility(
    expected_headers: Sequence[str], actual_headers: Sequence[str]
) -> HeaderCompatibility:
    """Set equality of stripped headers. Order does not decide compatibility."""
    expected = set(expected_headers)
    actual = set(actual_headers)
    missing = tuple(name for name in expected_headers if name not in actual)
    unexpected = tuple(name for name in actual_headers if name not in expected)
    return HeaderCompatibility(
        compatible=not missing and not unexpected,
        missing_columns=missing,
        unexpected_columns=unexpected,
    )


def compatibility_errors(result: HeaderCompatibility) -> tuple[str, ...]:
    if result.compatible:
        return ()
    errors = ["This source file is not compatible with the saved configuration."]
    if result.missing_columns:
        errors.append("Missing columns: " + ", ".join(result.missing_columns) + ".")
    if result.unexpected_columns:
        errors.append(
            "Unexpected columns: " + ", ".join(result.unexpected_columns) + "."
        )
    return tuple(errors)


def revision_difference(
    previous: RevisionSnapshot | None, current: RevisionSnapshot
) -> RevisionDifference:
    """Describe what changed from the previous revision of the same configuration."""
    if previous is None:
        return RevisionDifference(
            previous_revision_id=None,
            name_changed=False,
            content_changed=False,
            headers_added=(),
            headers_removed=(),
            header_order_changed=False,
            original_headers_changed=False,
            ignored_added=(),
            ignored_removed=(),
            field_changes=(),
        )
    added, removed, order_changed = _sequence_diff(previous.headers, current.headers)
    ignored_added, ignored_removed, _ignored_order = _sequence_diff(
        _strings(previous.mapping_document.get("ignored_columns")),
        _strings(current.mapping_document.get("ignored_columns")),
    )
    return RevisionDifference(
        previous_revision_id=previous.revision_id,
        name_changed=previous.name != current.name,
        content_changed=previous.content_hash != current.content_hash,
        headers_added=added,
        headers_removed=removed,
        header_order_changed=order_changed,
        original_headers_changed=previous.original_headers != current.original_headers,
        ignored_added=ignored_added,
        ignored_removed=ignored_removed,
        field_changes=_field_changes(
            _field_rows(previous.mapping_document.get("fields")),
            _field_rows(current.mapping_document.get("fields")),
        ),
    )


def _clean_name(name: object) -> tuple[str | None, str | None]:
    if not isinstance(name, str):
        return None, "A configuration name is required."
    cleaned = name.strip()
    if cleaned == "":
        return None, "A configuration name is required."
    if len(cleaned) > NAME_LIMIT:
        return None, f"A configuration name must be at most {NAME_LIMIT} characters."
    if any(ord(char) < 32 for char in cleaned):
        return (
            None,
            "A configuration name cannot include line breaks or other control characters.",
        )
    return cleaned, None


def _header_list(value: object, label: str) -> tuple[tuple[str, ...] | None, list[str]]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        return None, [f"{label} must be a list of column names."]
    return tuple(value), []


def _canonical_mapping(document: Mapping[str, object]) -> str:
    comparable = dict(document)
    ignored = comparable.get("ignored_columns")
    if isinstance(ignored, list) and all(isinstance(item, str) for item in ignored):
        comparable["ignored_columns"] = sorted(ignored)
    return json.dumps(
        comparable, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    )


def _sequence_diff(
    previous: Sequence[str], current: Sequence[str]
) -> tuple[tuple[str, ...], tuple[str, ...], bool]:
    previous_set = set(previous)
    current_set = set(current)
    added = tuple(name for name in current if name not in previous_set)
    removed = tuple(name for name in previous if name not in current_set)
    order_changed = not added and not removed and tuple(previous) != tuple(current)
    return added, removed, order_changed


def _strings(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str))


def _field_rows(value: object) -> dict[str, Mapping[str, object]]:
    if not isinstance(value, list):
        return {}
    rows: dict[str, Mapping[str, object]] = {}
    for item in value:
        if isinstance(item, Mapping) and isinstance(item.get("destination_field"), str):
            rows[item["destination_field"]] = item
    return rows


def _field_changes(
    previous: Mapping[str, Mapping[str, object]],
    current: Mapping[str, Mapping[str, object]],
) -> tuple[FieldChange, ...]:
    changes: list[FieldChange] = []
    for name in list(previous) + [name for name in current if name not in previous]:
        before = previous.get(name)
        after = current.get(name)
        if before is None or after is None:
            changes.append(
                FieldChange(
                    destination_field=name,
                    aspect="destination_field",
                    previous="present" if before is not None else "(none)",
                    current="present" if after is not None else "(none)",
                )
            )
            continue
        for aspect in _ASPECTS:
            left = _aspect_text(before.get(aspect))
            right = _aspect_text(after.get(aspect))
            if left != right:
                changes.append(
                    FieldChange(
                        destination_field=name,
                        aspect=aspect,
                        previous=left,
                        current=right,
                    )
                )
    return tuple(changes)


def _aspect_text(value: object) -> str:
    if value is None:
        return "(none)"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if not isinstance(item, Mapping):
                continue
            source = item.get("source_value")
            destination = item.get("destination_value")
            if isinstance(source, str) and isinstance(destination, str):
                parts.append(f"{source}→{destination}")
        return "; ".join(parts) if parts else "(none)"
    return str(value)
