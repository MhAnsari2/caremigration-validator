"""Transformation and target-format validation together. No database."""

from app.profiles import patient_profile
from app.source_record import SourceRecord, SourceValue
from app.target_format import OutputConstraint
from app.transformation import evaluate_transformation

FIELDS = patient_profile().source_field_names


def _record(number: int, line: int, **overrides: str) -> SourceRecord:
    values = {
        "patient_ref": f"PAT-{number}",
        "family_name": "North",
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


def _evaluate(*records: SourceRecord):
    profile = patient_profile()
    constraints = tuple(
        OutputConstraint(
            name=field.name,
            type_name=field.type_name,
            required=field.required,
            max_length=field.max_length,
            allowed_values=field.allowed_values,
        )
        for field in profile.target_fields
    )
    return evaluate_transformation(
        records, profile.transformation, constraints, profile.key_field
    )


def test_several_failures_reject_the_record_once_and_do_not_shorten_it() -> None:
    long_given = "A" * 41
    long_city = "C" * 81
    result = _evaluate(
        _record(
            2,
            6,
            administrative_sex="X",
            given_name=f"  {long_given}  ",
            city=long_city,
            middle_name="   ",
        )
    )
    assert result.records_considered == 1
    assert result.records_rejected == 1
    assert result.records_accepted == 0
    assert result.accepted == ()
    assert len(result.issues) == 3
    assert [(issue.check_id, issue.field) for issue in result.issues] == [
        ("OUT-LEN-01", "given_name"),
        ("TRN-MAP-01", "administrative_sex"),
        ("OUT-LEN-01", "city"),
    ]
    given = result.issues[0]
    assert given.source_value == f"  {long_given}  "
    assert "41 characters" in given.explanation
    assert result.issues[1].source_value == "X"
    assert "PAT-2" == result.issues[0].record_key


def test_a_valid_record_is_kept_beside_a_rejected_one() -> None:
    result = _evaluate(
        _record(2, 4, administrative_sex="X"),
        _record(
            1,
            3,
            patient_ref="PAT-1",
            family_name="  Ng  ",
            given_name="Ada  Lin",
            middle_name="   ",
            administrative_sex=" female ",
            city="  Example City  ",
            phone_number=" 000-000-0000 ",
        ),
    )
    assert result.records_rejected == 1
    assert result.records_accepted == 1
    assert result.accepted[0].record_number == 1
    assert result.accepted[0].source_line == 3
    assert dict(result.accepted[0].values) == {
        "patient_ref": "PAT-1",
        "family_name": "Ng",
        "given_name": "Ada  Lin",
        "middle_name": None,
        "date_of_birth": "1984-03-02",
        "administrative_sex": "F",
        "postal_code": None,
        "city": "Example City",
        "phone_number": "000-000-0000",
    }
    assert [issue.record_number for issue in result.issues] == [2]


def test_a_blank_required_field_is_not_filled_in() -> None:
    result = _evaluate(_record(1, 2, family_name="   ", given_name="   "))
    assert result.records_accepted == 0
    assert result.records_rejected == 1
    assert [(issue.check_id, issue.field, issue.source_value) for issue in result.issues] == [
        ("OUT-REQ-01", "family_name", "   "),
        ("OUT-REQ-01", "given_name", "   "),
    ]


def test_repeated_evaluation_is_identical() -> None:
    records = (
        _record(1, 2, administrative_sex="M"),
        _record(2, 3, administrative_sex="X", postal_code="P" * 20),
    )
    assert _evaluate(*records) == _evaluate(*records)
