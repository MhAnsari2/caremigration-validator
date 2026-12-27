"""Column mapping is deterministic and does not apply suggestions by itself."""

from app.ingestion import IngestionLimits, parse_csv
from app.mapping import (
    annotate_issues,
    project_records,
    require_mapping,
    suggest_mappings,
    transformation_rules,
    validate_mapping,
)
from app.profiles import patient_profile
from app.readiness import evaluate_readiness
from app.transformation import evaluate_transformation
from app.target_format import OutputConstraint

PROFILE = patient_profile()
LIMITS = IngestionLimits(max_file_size_bytes=1024 * 1024, max_rows=100)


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


def _document(fields: list[dict], ignored: list[str] | None = None) -> dict:
    return {
        "profile_id": PROFILE.id,
        "profile_version": PROFILE.version,
        "fields": fields,
        "ignored_columns": ignored or [],
    }


def _parsed(text: str):
    return parse_csv(text.encode("utf-8"), limits=LIMITS)


def _clinic_document() -> dict:
    return _document(
        [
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
        ["Notes"],
    )


def _constraints():
    return tuple(
        OutputConstraint(
            name=field.name,
            type_name=field.type_name,
            required=field.required,
            max_length=field.max_length,
            allowed_values=field.allowed_values,
        )
        for field in PROFILE.target_fields
    )


def test_suggestions_are_not_a_mapping() -> None:
    suggestions = suggest_mappings(("Id", "LAST", "MRN"), PROFILE)
    suggested = {item.destination_field: item.source_column for item in suggestions}
    assert "patient_ref" not in suggested
    assert suggested["family_name"] == "LAST"
    result = validate_mapping(
        _document([]),
        ("Id", "LAST", "MRN"),
        ("Id", "LAST", "MRN"),
        PROFILE,
    )
    assert result.accepted is False
    assert result.mapping is None


def test_required_fields_and_the_business_key_must_be_mapped() -> None:
    document = _clinic_document()
    for field in document["fields"]:
        if field["destination_field"] == "patient_ref":
            field["source_column"] = None
            field["absent"] = False
    result = validate_mapping(
        document,
        ("MRN", "Last Name", "First Name", "DOB", "Sex", "City Name", "Postal", "Notes"),
        ("MRN", "Last Name", "First Name", "DOB", "Sex", "City Name", "Postal", "Notes"),
        PROFILE,
    )
    assert result.accepted is False
    assert any("patient_ref" in error and "business key" in error for error in result.errors)


def test_optional_absence_is_distinct_from_an_empty_cell() -> None:
    text = "MRN,Last Name,First Name,DOB,Sex,City Name,Postal,Notes\nCL-1,Ng,Mina,04/12/1988,Female,Example City,,note\n"
    parsed = _parsed(text)
    mapping = require_mapping(
        _clinic_document(), parsed.headers, parsed.original_headers, PROFILE
    )
    projected = project_records(parsed.records, mapping)
    assert projected[0].field("phone_number") == ""
    assert projected[0].field("postal_code") == ""
    assert mapping.binding("phone_number").absent is True
    assert mapping.binding("postal_code").absent is False
    assert parsed.records[0].field("Postal") == ""
    assert "phone_number" not in {item.name for item in parsed.records[0].values}
    assert parsed.records[0].record_number == 1
    assert parsed.records[0].source_line == 2


def test_selected_date_format_is_used_and_invalid_dates_are_not_rewritten() -> None:
    text = "MRN,Last Name,First Name,DOB,Sex,City Name,Postal,Notes\nCL-1,Ng,Mina,04/12/1988,Female,Example City,00001,note\nCL-2,Shah,Priya,02/31/1992,Female,Example City,00002,note\n"
    parsed = _parsed(text)
    mapping = require_mapping(
        _clinic_document(), parsed.headers, parsed.original_headers, PROFILE
    )
    projected = project_records(parsed.records, mapping)
    assert projected[0].field("date_of_birth") == "1988-04-12"
    assert projected[1].field("date_of_birth") == "02/31/1992"
    day_first = _clinic_document()
    for field in day_first["fields"]:
        if field["destination_field"] == "date_of_birth":
            field["date_format"] = "DD/MM/YYYY"
    day_mapping = require_mapping(
        day_first, parsed.headers, parsed.original_headers, PROFILE
    )
    day_projected = project_records(parsed.records, day_mapping)
    assert day_projected[0].field("date_of_birth") == "1988-12-04"
    readiness = evaluate_readiness(projected, PROFILE.readiness)
    assert readiness.records_read == 2
    assert readiness.records_rejected == 1
    issue = readiness.issues[0]
    annotated = annotate_issues((issue,), parsed.records, mapping)[0]
    assert annotated.source_value == "02/31/1992"
    assert "DOB" in annotated.explanation
    assert "MM/DD/YYYY" in annotated.explanation
    assert "was not rewritten" in annotated.explanation


def test_iso_text_is_rejected_when_a_different_date_format_is_selected() -> None:
    text = "MRN,Last Name,First Name,DOB,Sex,City Name,Postal,Notes\nCL-1,Ng,Mina,1988-04-12,Female,Example City,00001,note\n"
    parsed = _parsed(text)
    mapping = require_mapping(
        _clinic_document(), parsed.headers, parsed.original_headers, PROFILE
    )
    projected = project_records(parsed.records, mapping)
    readiness = evaluate_readiness(projected, PROFILE.readiness)
    assert readiness.records_rejected == 1
    annotated = annotate_issues(readiness.issues, parsed.records, mapping)[0]
    assert annotated.source_value == "1988-04-12"
    assert not annotated.source_value.startswith(" ")


def test_unmapped_codes_stay_unmapped_even_when_the_profile_knows_them() -> None:
    text = "MRN,Last Name,First Name,DOB,Sex,City Name,Postal,Notes\nCL-1,Ng,Mina,04/12/1988,female,Example City,00001,note\n"
    parsed = _parsed(text)
    mapping = require_mapping(
        _clinic_document(), parsed.headers, parsed.original_headers, PROFILE
    )
    projected = project_records(parsed.records, mapping)
    readiness = evaluate_readiness(projected, PROFILE.readiness)
    assert readiness.records_eligible == 1
    outcome = evaluate_transformation(
        projected,
        transformation_rules(PROFILE, mapping),
        _constraints(),
        PROFILE.key_field,
    )
    assert outcome.records_rejected == 1
    assert outcome.issues[0].check_id == "TRN-MAP-01"
    assert outcome.issues[0].source_value == "female"
    assert outcome.records_accepted == 0


def test_reviewed_code_and_absent_optional_fields_flow_through_transformation() -> None:
    text = "MRN,Last Name,First Name,DOB,Sex,City Name,Postal,Notes\nCL-1,Ng,Mina,04/12/1988,Female,Example City,,note\n"
    parsed = _parsed(text)
    mapping = require_mapping(
        _clinic_document(), parsed.headers, parsed.original_headers, PROFILE
    )
    projected = project_records(parsed.records, mapping)
    outcome = evaluate_transformation(
        projected,
        transformation_rules(PROFILE, mapping),
        _constraints(),
        PROFILE.key_field,
    )
    assert outcome.records_accepted == 1
    values = dict(outcome.accepted[0].values)
    assert values["administrative_sex"] == "F"
    assert values["date_of_birth"] == "1988-04-12"
    assert values["middle_name"] is None
    assert values["phone_number"] is None
    assert values["postal_code"] is None
    assert "Notes" not in values
    assert parsed.records[0].field("Notes") == "note"


def test_duplicate_business_keys_are_rejected_for_every_copy() -> None:
    text = "MRN,Last Name,First Name,DOB,Sex,City Name,Postal,Notes\nCL-1,Ng,Mina,04/12/1988,Female,Example City,00001,one\nCL-1,Okoye,Sam,11/03/1979,Male,Example City,00002,two\n"
    parsed = _parsed(text)
    mapping = require_mapping(
        _clinic_document(), parsed.headers, parsed.original_headers, PROFILE
    )
    projected = project_records(parsed.records, mapping)
    readiness = evaluate_readiness(projected, PROFILE.readiness)
    assert readiness.records_read == 2
    assert readiness.records_rejected == 2
    assert readiness.records_eligible == 0
    assert {issue.check_id for issue in readiness.issues} == {"RDY-DUP-01"}


def test_undecided_source_columns_are_refused() -> None:
    document = _clinic_document()
    document["ignored_columns"] = []
    result = validate_mapping(
        document,
        ("MRN", "Last Name", "First Name", "DOB", "Sex", "City Name", "Postal", "Notes"),
        ("MRN", "Last Name", "First Name", "DOB", "Sex", "City Name", "Postal", "Notes"),
        PROFILE,
    )
    assert result.accepted is False
    assert any("Notes" in error for error in result.errors)


def test_original_header_text_is_kept_on_the_mapping() -> None:
    text = "MRN, Last Name ,First Name,DOB,Sex,City Name,Postal,Notes\nCL-1,Ng,Mina,04/12/1988,Female,Example City,00001,note\n"
    parsed = _parsed(text)
    document = _clinic_document()
    for field in document["fields"]:
        if field["destination_field"] == "family_name":
            field["source_column"] = "Last Name"
    mapping = require_mapping(
        document, parsed.headers, parsed.original_headers, PROFILE
    )
    assert mapping.headers[1] == "Last Name"
    assert mapping.original_headers[1] == " Last Name "
    projected = project_records(parsed.records, mapping)
    assert projected[0].field("family_name") == "Ng"
    assert parsed.records[0].values[1].value == "Ng"
