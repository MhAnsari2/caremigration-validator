"""Loader decisions with a stand-in writer. No database and no transformation."""

import pytest

from app.destination import PATIENT_FIELDS, TargetConstraintRefusal
from app.loader import LoadRecord, load_records
from app.profiles import patient_profile


def _record(number: int, **overrides: str | None) -> LoadRecord:
    values = {
        "patient_ref": f"PAT-{number}",
        "family_name": "Ng",
        "given_name": "Ada",
        "middle_name": None,
        "date_of_birth": "1984-03-02",
        "administrative_sex": "F",
        "postal_code": None,
        "city": "Example City",
        "phone_number": "000-000-0000",
    }
    values.update(overrides)
    return LoadRecord(
        record_number=number,
        source_line=number + 1,
        values=tuple((name, values[name]) for name in PATIENT_FIELDS),
    )


def test_destination_columns_follow_the_profile_contract() -> None:
    profile = patient_profile()
    assert PATIENT_FIELDS == tuple(field.name for field in profile.target_fields)


def test_empty_input_writes_nothing() -> None:
    def write(_values) -> None:
        raise AssertionError("empty load must not write")

    outcome = load_records((), write)
    assert outcome.loaded == 0
    assert outcome.blocked == 0
    assert outcome.issues == ()


def test_a_constraint_refusal_keeps_the_other_records() -> None:
    written: list[str] = []

    def write(values) -> None:
        key = dict(values)["patient_ref"]
        written.append(key)
        if key == "PAT-2":
            raise TargetConstraintRefusal(
                constraint="patients_administrative_sex_allowed",
                field="administrative_sex",
                attempted_value="X",
            )

    outcome = load_records(
        (_record(1), _record(2, administrative_sex="X"), _record(3)),
        write,
    )
    assert written == ["PAT-1", "PAT-2", "PAT-3"]
    assert outcome.loaded == 2
    assert outcome.blocked == 1
    issue = outcome.issues[0]
    assert issue.record_key == "PAT-2"
    assert issue.record_number == 2
    assert issue.field == "administrative_sex"
    assert issue.database_constraint == "patients_administrative_sex_allowed"
    assert issue.attempted_value == "X"
    assert issue.check_id == "LOAD-DB-01"
    assert "source line 3" in issue.explanation
    assert "patients_administrative_sex_allowed" in issue.explanation


def test_an_unexpected_failure_stops_the_load() -> None:
    written: list[str] = []

    def write(values) -> None:
        key = dict(values)["patient_ref"]
        written.append(key)
        if key == "PAT-2":
            raise RuntimeError("destination unavailable")

    with pytest.raises(RuntimeError, match="destination unavailable"):
        load_records((_record(1), _record(2), _record(3)), write)
    assert written == ["PAT-1", "PAT-2"]


def test_a_facility_refusal_uses_the_facility_business_key() -> None:
    record = LoadRecord(
        record_number=4,
        source_line=5,
        values=(("facility_ref", "FAC-4"), ("facility_name", "North")),
    )

    def write(_values) -> None:
        raise TargetConstraintRefusal(
            constraint="facilities_facility_type_allowed",
            field="facility_type",
            attempted_value="ward",
        )

    outcome = load_records((record,), write, key_field="facility_ref")
    assert outcome.blocked == 1
    assert outcome.issues[0].record_key == "FAC-4"
    assert outcome.issues[0].field == "facility_type"


def test_a_missing_business_key_uses_the_record_number() -> None:
    def write(values) -> None:
        if dict(values)["patient_ref"] is None:
            raise TargetConstraintRefusal(
                constraint="patients_patient_ref_required",
                field="patient_ref",
                attempted_value="null",
            )

    outcome = load_records((_record(4, patient_ref=None),), write)
    assert outcome.blocked == 1
    assert outcome.issues[0].record_key == "record-4"
    assert outcome.issues[0].attempted_value == "null"
