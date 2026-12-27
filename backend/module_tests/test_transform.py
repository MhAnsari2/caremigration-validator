"""Transformation rules. No database and no HTTP server.

Expected values are written out below. They are not produced by calling the
transformer and then copying its result.
"""

import ast
from pathlib import Path

import pytest

from app.profiles import find_profile, patient_profile
from app.source_record import SourceRecord, SourceValue
from app.transform import (
    UNMAPPED_ID,
    CalendarDateRule,
    CopyRule,
    MapEntry,
    MapRule,
    TrimRule,
    transform_record,
)

FIELDS = (
    "patient_ref",
    "family_name",
    "given_name",
    "middle_name",
    "date_of_birth",
    "administrative_sex",
    "postal_code",
    "city",
    "phone_number",
)

# Handwritten target values for the spaced source record below.
NORMALIZED = {
    "patient_ref": "PAT-7",
    "family_name": "Ng",
    "given_name": "Ada  Lin",
    "middle_name": None,
    "date_of_birth": "1984-03-02",
    "administrative_sex": "F",
    "postal_code": None,
    "city": "Example City",
    "phone_number": "000-000-0000",
}


def _record(number: int, line: int, **overrides: str) -> SourceRecord:
    values = {
        "patient_ref": "PAT-7",
        "family_name": "Ng",
        "given_name": "Ada",
        "middle_name": "",
        "date_of_birth": "1984-03-02",
        "administrative_sex": "F",
        "postal_code": "",
        "city": "",
        "phone_number": "",
    }
    values.update(overrides)
    return SourceRecord(
        record_number=number,
        source_line=line,
        values=tuple(
            SourceValue(name=name, value=values[name], column_index=index)
            for index, name in enumerate(FIELDS)
        ),
    )


def _shipped_rules():
    return patient_profile().transformation


def _values(record: SourceRecord) -> dict[str, str | None]:
    transformed = transform_record(record, _shipped_rules())
    return {outcome.name: outcome.value for outcome in transformed.outcomes}


def test_transformer_module_has_no_io_dependencies() -> None:
    source = Path(__file__).resolve().parents[1].joinpath("app", "transform.py")
    tree = ast.parse(source.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    joined = " ".join(modules)
    assert "fastapi" not in joined
    assert "psycopg" not in joined
    assert "pathlib" not in joined
    assert "app.repository" not in modules
    assert "app.db" not in modules
    assert "app.profiles" not in modules
    assert "app.target_format" not in modules


def test_whitespace_dates_optional_blanks_and_sex_codes_match_the_handwritten_output() -> None:
    source = _record(
        2,
        4,
        patient_ref="PAT-7",
        family_name="  Ng  ",
        given_name="Ada  Lin",
        middle_name="   ",
        date_of_birth="1984-03-02",
        administrative_sex=" female ",
        postal_code="",
        city="  Example City  ",
        phone_number=" 000-000-0000 ",
    )
    transformed = transform_record(source, _shipped_rules())
    assert transformed.record_number == 2
    assert transformed.source_line == 4
    assert {item.name: item.value for item in transformed.outcomes} == NORMALIZED
    assert all(item.failure is None for item in transformed.outcomes)
    assert source.field("family_name") == "  Ng  "
    assert source.field("administrative_sex") == " female "
    assert source.field("given_name") == "Ada  Lin"


def test_configured_sex_spellings_map_and_unlisted_codes_do_not() -> None:
    assert _values(_record(1, 2, administrative_sex="F"))["administrative_sex"] == "F"
    assert _values(_record(1, 2, administrative_sex="MALE"))["administrative_sex"] == "M"
    assert _values(_record(1, 2, administrative_sex=" Unknown "))["administrative_sex"] == "U"
    spaced = _record(3, 5, administrative_sex="  X  ")
    failed = transform_record(spaced, _shipped_rules())
    sex = next(item for item in failed.outcomes if item.name == "administrative_sex")
    assert sex.value is None
    assert sex.failure is not None
    assert sex.failure.check_id == UNMAPPED_ID
    assert sex.failure.check_name == "Administrative sex code is not mapped"
    assert sex.failure.source_value == "  X  "
    assert sex.failure.output_constraint == "administrative_sex maps to one of F, M, U"
    assert "was not replaced" in sex.failure.explanation
    given = next(item for item in failed.outcomes if item.name == "given_name")
    assert given.value == "Ada"


def test_an_unsupported_facility_type_names_that_field() -> None:
    profile = find_profile("profile-facility-v1")
    assert profile is not None
    values = {name: "" for name in profile.source_field_names}
    values["facility_type"] = "urgent-care"
    record = SourceRecord(
        record_number=4,
        source_line=5,
        values=tuple(
            SourceValue(name=name, value=values[name], column_index=index)
            for index, name in enumerate(profile.source_field_names)
        ),
    )
    failed = transform_record(record, profile.transformation)
    outcome = next(item for item in failed.outcomes if item.name == "facility_type")
    assert outcome.value is None
    assert outcome.failure is not None
    assert outcome.failure.check_id == UNMAPPED_ID
    assert outcome.failure.check_name == "Facility type code is not mapped"
    assert "sex" not in outcome.failure.check_name.casefold()


def test_mapping_table_is_the_profile_data_not_a_fixed_code_list() -> None:
    rules = (
        CopyRule("patient_ref"),
        MapRule("administrative_sex", (MapEntry("Zed", "U"),)),
    )
    mapped = transform_record(
        _record(1, 2, administrative_sex="Zed"),
        rules,
    )
    sex = next(item for item in mapped.outcomes if item.name == "administrative_sex")
    assert sex.value == "U"
    assert sex.failure is None
    refused = transform_record(
        _record(1, 2, administrative_sex="F"),
        rules,
    )
    failure = next(item for item in refused.outcomes if item.name == "administrative_sex")
    assert failure.value is None
    assert failure.failure is not None
    assert failure.failure.check_id == UNMAPPED_ID


def test_dates_are_not_rewritten_to_make_them_valid() -> None:
    assert _values(_record(1, 2, date_of_birth="1984-03-02"))["date_of_birth"] == "1984-03-02"
    spaced = transform_record(
        _record(1, 2, date_of_birth=" 1984-03-02"),
        _shipped_rules(),
    )
    born = next(item for item in spaced.outcomes if item.name == "date_of_birth")
    assert born.value is None
    assert born.failure is not None
    assert born.failure.check_id == "TRN-DATE-01"
    assert born.failure.source_value == " 1984-03-02"
    impossible = transform_record(
        _record(1, 2, date_of_birth="1984-02-31"),
        _shipped_rules(),
    )
    bad = next(item for item in impossible.outcomes if item.name == "date_of_birth")
    assert bad.value is None
    assert bad.failure is not None
    blank = transform_record(_record(1, 2, date_of_birth=""), _shipped_rules())
    empty = next(item for item in blank.outcomes if item.name == "date_of_birth")
    assert empty.value is None
    assert empty.failure is None


def test_business_key_is_copied_and_long_text_is_not_shortened() -> None:
    copied = transform_record(
        _record(1, 2, patient_ref=" PAT-7 "),
        (CopyRule("patient_ref"),),
    )
    assert copied.outcomes[0].value == " PAT-7 "
    long_name = "A" * 41
    kept = _values(_record(1, 2, given_name=f"  {long_name}  "))
    assert kept["given_name"] == long_name
    assert len(kept["given_name"] or "") == 41


def test_the_same_record_transforms_the_same_way_twice() -> None:
    source = _record(4, 8, administrative_sex=" male ", city="  Example City  ")
    assert transform_record(source, _shipped_rules()) == transform_record(
        source, _shipped_rules()
    )


def test_unknown_date_representation_is_refused() -> None:
    with pytest.raises(ValueError, match="does not invent"):
        transform_record(
            _record(1, 2),
            (CalendarDateRule("date_of_birth", "DD/MM/YYYY"),),
        )
