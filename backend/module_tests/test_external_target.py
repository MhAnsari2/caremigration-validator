"""Exported-file mapping and representation, without a database."""

import pytest

from app.comparison import ComparedRecord, compare_records
from app.external_target import (
    RepresentationRejected,
    parse_export,
    read_compared_records,
    validate_external_mapping,
)
from app.ingestion import IngestionLimits, IngestionRejected, ingest_csv
from app.profiles import patient_profile

LIMITS = IngestionLimits(max_file_size_bytes=5_000_000, max_rows=10_000)
PROFILE = patient_profile()


def _document(**overrides):
    fields = []
    for field in PROFILE.target_fields:
        fields.append(
            {
                "destination_field": field.name,
                "source_column": field.name,
                "absent": False,
                "date_format": "YYYY-MM-DD" if field.type_name == "date" else None,
            }
        )
    document = {
        "profile_id": PROFILE.id,
        "profile_version": PROFILE.version,
        "empty_is_null": True,
        "null_token": None,
        "fields": fields,
        "ignored_columns": [],
    }
    document.update(overrides)
    return document


def _csv(body: str):
    parsed = parse_export(body.encode("utf-8"), limits=LIMITS)
    result = validate_external_mapping(
        _document(), parsed.headers, parsed.original_headers, PROFILE
    )
    assert result.mapping is not None, result.errors
    return parsed, result.mapping


def test_empty_cell_is_null_only_when_declared() -> None:
    parsed, mapping = _csv(
        "patient_ref,family_name,given_name,middle_name,date_of_birth,"
        "administrative_sex,postal_code,city,phone_number\n"
        "PAT-1,Ng,Ada,,1984-03-02,F,SYN-100,Example City,000-000-0000\n"
    )
    values = dict(read_compared_records(parsed.records, mapping)[0].values)
    assert values["middle_name"] is None

    parsed = parse_export(
        (
            "patient_ref,family_name,given_name,middle_name,date_of_birth,"
            "administrative_sex,postal_code,city,phone_number\n"
            "PAT-1,Ng,Ada,,1984-03-02,F,SYN-100,Example City,000-000-0000\n"
        ).encode(),
        limits=LIMITS,
    )
    literal = validate_external_mapping(
        _document(empty_is_null=False),
        parsed.headers,
        parsed.original_headers,
        PROFILE,
    )
    assert literal.mapping is not None
    values = dict(read_compared_records(parsed.records, literal.mapping)[0].values)
    assert values["middle_name"] == ""


def test_null_token_matches_exactly_and_values_are_not_trimmed() -> None:
    text = (
        "patient_ref,family_name,given_name,middle_name,date_of_birth,"
        "administrative_sex,postal_code,city,phone_number\n"
        "PAT-1,Ng, Ada ,(null),1984-03-02,F,SYN-100,Example City,000-000-0000\n"
    )
    parsed = parse_export(text.encode(), limits=LIMITS)
    mapped = validate_external_mapping(
        _document(empty_is_null=False, null_token="(null)"),
        parsed.headers,
        parsed.original_headers,
        PROFILE,
    )
    assert mapped.mapping is not None
    values = dict(read_compared_records(parsed.records, mapped.mapping)[0].values)
    assert values["given_name"] == " Ada "
    assert values["middle_name"] is None


def test_a_date_that_does_not_match_the_declared_format_is_not_rewritten() -> None:
    parsed, mapping = _csv(
        "patient_ref,family_name,given_name,middle_name,date_of_birth,"
        "administrative_sex,postal_code,city,phone_number\n"
        "PAT-1,Ng,Ada,,03/02/1984,F,SYN-100,Example City,000-000-0000\n"
    )
    try:
        read_compared_records(parsed.records, mapping)
    except RepresentationRejected as error:
        assert "03/02/1984" in error.message
        assert "not rewritten" in error.message
    else:
        raise AssertionError("expected the date to be rejected")


def test_the_business_key_and_every_column_must_be_explicit() -> None:
    parsed = parse_export(
        (
            "mrn,family_name,given_name,middle_name,date_of_birth,"
            "administrative_sex,postal_code,city,phone_number,note\n"
            "PAT-1,Ng,Ada,,1984-03-02,F,SYN-100,Example City,000-000-0000,keep\n"
        ).encode(),
        limits=LIMITS,
    )
    missing_key = _document()
    for field in missing_key["fields"]:
        if field["destination_field"] == "patient_ref":
            field["source_column"] = None
            field["absent"] = True
    rejected = validate_external_mapping(
        missing_key, parsed.headers, parsed.original_headers, PROFILE
    )
    assert rejected.mapping is None
    assert any("business key" in error for error in rejected.errors)

    unnamed = _document()
    for field in unnamed["fields"]:
        if field["destination_field"] == "patient_ref":
            field["source_column"] = "mrn"
    rejected = validate_external_mapping(
        unnamed, parsed.headers, parsed.original_headers, PROFILE
    )
    assert rejected.mapping is None
    assert any("note" in error for error in rejected.errors)

    unnamed["ignored_columns"] = ["note"]
    accepted = validate_external_mapping(
        unnamed, parsed.headers, parsed.original_headers, PROFILE
    )
    assert accepted.mapping is not None
    assert accepted.mapping.ignored_columns == ("note",)


def test_duplicate_export_keys_fail_inside_the_comparison_engine() -> None:
    parsed, mapping = _csv(
        "patient_ref,family_name,given_name,middle_name,date_of_birth,"
        "administrative_sex,postal_code,city,phone_number\n"
        "PAT-1,Ng,Ada,,1984-03-02,F,SYN-100,Example City,000-000-0000\n"
        "PAT-1,Ng,Bea,,1984-03-02,F,SYN-100,Example City,000-000-0000\n"
    )
    actual = read_compared_records(parsed.records, mapping)
    try:
        compare_records(actual[:1], actual, key_field="patient_ref")
    except Exception as error:
        assert "more than one record" in str(error)
    else:
        raise AssertionError("expected duplicate keys to fail comparison")


HEADER_ONLY = (
    "patient_ref,family_name,given_name,middle_name,date_of_birth,"
    "administrative_sex,postal_code,city,phone_number\n"
).encode("utf-8")


def test_header_only_export_is_zero_records_and_reports_missing() -> None:
    parsed = parse_export(HEADER_ONLY, limits=LIMITS)
    assert parsed.records == ()
    accepted = validate_external_mapping(
        _document(), parsed.headers, parsed.original_headers, PROFILE
    )
    assert accepted.mapping is not None, accepted.errors
    assert read_compared_records(parsed.records, accepted.mapping) == ()
    report = compare_records(
        (
            ComparedRecord(
                values=(
                    ("patient_ref", "PAT-1"),
                    ("family_name", "Northgate"),
                )
            ),
        ),
        (),
        key_field="patient_ref",
        actual_label="exported file",
        read_phrase="the exported target file",
        record_phrase="exported record",
    )
    assert report.expected_records == 1
    assert report.target_records_found == 0
    assert report.matching == 0
    assert report.missing == 1
    assert report.changed == 0
    assert report.unexpected == 0
    assert report.issues[0].finding == "missing"


def test_empty_export_is_rejected_and_source_ingest_still_requires_records() -> None:
    with pytest.raises(IngestionRejected) as empty:
        parse_export(b"", limits=LIMITS)
    assert empty.value.code == "empty_file"
    assert empty.value.message == "The source file is empty."
    with pytest.raises(IngestionRejected) as blank:
        parse_export(b" \n\n", limits=LIMITS)
    assert blank.value.message == "The source file is empty."
    with pytest.raises(IngestionRejected) as source:
        ingest_csv(
            HEADER_ONLY,
            field_names=PROFILE.source_field_names,
            profile_id=PROFILE.id,
            profile_version=PROFILE.version,
            limits=LIMITS,
        )
    assert source.value.code == "empty_file"
    assert "no records" in source.value.message
