"""Configuration documents, hashes, and revision differences. No database."""

from app.configurations import (
    ConfigurationRejected,
    RevisionSnapshot,
    assess_compatibility,
    content_hash,
    prepare_configuration,
    revision_difference,
    same_mapping_document,
)
from app.discovery import MAX_DISCOVERY_COLUMNS
from app.profiles import patient_profile

PATIENT_PROFILE = patient_profile()

HEADERS = (
    "MRN",
    "Last Name",
    "First Name",
    "DOB",
    "Sex",
    "City Name",
    "Postal",
    "Notes",
)


def _field(
    name: str,
    source: str | None,
    *,
    absent: bool = False,
    date_format: str | None = None,
    codes_reviewed: bool = False,
    code_values: list[dict[str, str]] | None = None,
) -> dict:
    return {
        "destination_field": name,
        "source_column": source,
        "absent": absent,
        "date_format": date_format,
        "codes_reviewed": codes_reviewed,
        "code_values": code_values or [],
    }


def _mapping() -> dict:
    return {
        "profile_id": PATIENT_PROFILE.id,
        "profile_version": PATIENT_PROFILE.version,
        "ignored_columns": ["Notes"],
        "fields": [
            _field("patient_ref", "MRN"),
            _field("family_name", "Last Name"),
            _field("given_name", "First Name"),
            _field("middle_name", None, absent=True),
            _field("date_of_birth", "DOB", date_format="MM/DD/YYYY"),
            _field(
                "administrative_sex",
                "Sex",
                codes_reviewed=True,
                code_values=[
                    {"source_value": "Female", "destination_value": "F"},
                    {"source_value": "Male", "destination_value": "M"},
                ],
            ),
            _field("postal_code", "Postal"),
            _field("city", "City Name"),
            _field("phone_number", None, absent=True),
        ],
    }


def _prepare(name: str = "Clinic roster", mapping: dict | None = None, headers=HEADERS):
    document = mapping if mapping is not None else _mapping()
    return prepare_configuration(
        name=name,
        column_mapping=document,
        source_headers=list(headers),
        original_headers=list(headers),
        profile=PATIENT_PROFILE,
    )


def test_content_hash_is_stable_and_ignores_the_name_and_key_order() -> None:
    first = _prepare("Clinic roster")
    second = _prepare("  Clinic roster  ")
    shuffled = _mapping()
    shuffled["fields"] = list(reversed(shuffled["fields"]))
    shuffled = {
        "ignored_columns": shuffled["ignored_columns"],
        "fields": shuffled["fields"],
        "profile_version": shuffled["profile_version"],
        "profile_id": shuffled["profile_id"],
    }
    third = _prepare("Another name", shuffled)
    assert first.name == "Clinic roster"
    assert first.content_hash == second.content_hash == third.content_hash
    assert first.content_hash == content_hash(first.canonical_json)
    assert len(first.content_hash) == 64


def test_a_reviewed_code_change_changes_the_hash() -> None:
    changed = _mapping()
    changed["fields"][5]["code_values"] = [
        {"source_value": "Female", "destination_value": "F"},
        {"source_value": "Male", "destination_value": "U"},
    ]
    assert _prepare(mapping=changed).content_hash != _prepare().content_hash


def test_invalid_configuration_is_rejected_without_a_partial_document() -> None:
    mapping = _mapping()
    mapping["fields"] = [
        field for field in mapping["fields"] if field["destination_field"] != "given_name"
    ]
    try:
        _prepare(mapping=mapping)
    except ConfigurationRejected as error:
        assert any("given_name" in item for item in error.errors)
    else:
        raise AssertionError("expected the configuration to be rejected")


def test_mapping_equality_ignores_ignored_column_order() -> None:
    left = _mapping()
    right = _mapping()
    right["ignored_columns"] = ["Notes"]
    left["ignored_columns"] = ["Notes"]
    extra = _mapping()
    extra["ignored_columns"] = ["Comment", "Notes"]
    reversed_ignored = _mapping()
    reversed_ignored["ignored_columns"] = ["Notes", "Comment"]
    assert same_mapping_document(extra, reversed_ignored)
    assert not same_mapping_document(left, extra)


def test_configuration_headers_use_discovery_restrictions() -> None:
    ambiguous = ["MRN", "mrn", *HEADERS[1:]]
    _assert_rejected(ambiguous, ambiguous, "ambiguous")
    empty = list(HEADERS)
    empty[-1] = " "
    _assert_rejected(empty, empty, "empty header")
    nulled = list(HEADERS)
    nulled[-1] = "Notes\x00"
    _assert_rejected(nulled, nulled, "null character")
    wide = [f"c{index}" for index in range(MAX_DISCOVERY_COLUMNS + 1)]
    _assert_rejected(wide, wide, str(MAX_DISCOVERY_COLUMNS))


def _assert_rejected(source: list[str], original: list[str], fragment: str) -> None:
    try:
        prepare_configuration(
            name="Clinic roster",
            column_mapping=_mapping(),
            source_headers=source,
            original_headers=original,
            profile=PATIENT_PROFILE,
        )
    except ConfigurationRejected as error:
        assert fragment in error.message
    else:
        raise AssertionError(f"expected a rejection containing {fragment!r}")


def test_header_compatibility_ignores_order_and_reports_differences() -> None:
    same = assess_compatibility(HEADERS, tuple(reversed(HEADERS)))
    assert same.compatible
    shifted = assess_compatibility(HEADERS, HEADERS[:-1] + ("Comment",))
    assert not shifted.compatible
    assert shifted.missing_columns == ("Notes",)
    assert shifted.unexpected_columns == ("Comment",)


def test_revision_difference_names_the_changed_rule() -> None:
    original = _prepare()
    changed = _mapping()
    changed["fields"][4]["date_format"] = "DD/MM/YYYY"
    revised = _prepare("Clinic roster revised", changed)
    difference = revision_difference(
        RevisionSnapshot(
            revision_id="rev-1",
            name=original.name,
            content_hash=original.content_hash,
            headers=original.headers,
            original_headers=original.original_headers,
            mapping_document=original.mapping_document,
        ),
        RevisionSnapshot(
            revision_id="rev-2",
            name=revised.name,
            content_hash=revised.content_hash,
            headers=revised.headers,
            original_headers=revised.original_headers,
            mapping_document=revised.mapping_document,
        ),
    )
    assert difference.name_changed
    assert difference.content_changed
    assert difference.field_changes
    assert any(
        change.destination_field == "date_of_birth"
        and change.aspect == "date_format"
        and change.previous == "MM/DD/YYYY"
        and change.current == "DD/MM/YYYY"
        for change in difference.field_changes
    )
