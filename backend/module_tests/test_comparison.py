"""Comparison and finding identity. No database and no API."""

from datetime import date, datetime

import pytest

from app.comparison import (
    ABSENT,
    NULL_VALUE,
    OBSOLETE_FINDING_SENTENCE,
    ComparedRecord,
    ComparisonError,
    ComparisonIssue,
    StoredVerificationFinding,
    compare_records,
    reconcile_findings,
)
from app.target_reader import normalize_destination_value


def _record(**overrides: str | None) -> ComparedRecord:
    values = {
        "patient_ref": "PAT-1",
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
    return ComparedRecord(values=tuple(values.items()))


def _stored(issue: ComparisonIssue, **overrides: str) -> StoredVerificationFinding:
    payload = {
        "id": "iss-100",
        "record_key": issue.record_key,
        "finding": issue.finding,
        "field": issue.field,
        "resolution": "unreviewed",
        "note": "",
        "explanation": issue.explanation,
        "expected_value": issue.expected_value,
        "found_value": issue.found_value,
        "check_id": issue.check_id,
        "check_name": issue.check_name,
        "severity": issue.severity,
    }
    payload.update(overrides)
    return StoredVerificationFinding(**payload)


def test_an_unchanged_record_matches_including_nulls() -> None:
    result = compare_records((_record(),), (_record(),), key_field="patient_ref")
    assert result.expected_records == 1
    assert result.target_records_found == 1
    assert result.matching == 1
    assert result.missing == 0
    assert result.unexpected == 0
    assert result.changed == 0
    assert result.issues == ()


def test_empty_sides_match() -> None:
    result = compare_records((), (), key_field="patient_ref")
    assert result.expected_records == 0
    assert result.target_records_found == 0
    assert result.matching == 0
    assert result.issues == ()


def test_a_missing_record_is_one_finding_with_expected_values() -> None:
    result = compare_records((_record(),), (), key_field="patient_ref")
    assert result.missing == 1
    assert result.matching == 0
    issue = result.issues[0]
    assert issue.finding == "missing"
    assert issue.field == "patient_ref"
    assert issue.expected_value == "PAT-1"
    assert issue.found_value == ABSENT
    assert issue.check_id == "VFY-MISS-01"
    assert "middle_name=(null)" in issue.explanation
    assert "date_of_birth=1984-03-02" in issue.explanation


def test_an_unexpected_record_reports_the_found_values() -> None:
    result = compare_records((), (_record(patient_ref="PAT-9"),), key_field="patient_ref")
    assert result.unexpected == 1
    assert result.expected_records == 0
    assert result.target_records_found == 1
    issue = result.issues[0]
    assert issue.finding == "unexpected"
    assert issue.expected_value == ABSENT
    assert issue.found_value == "PAT-9"
    assert issue.severity == "medium"
    assert "PAT-9" in issue.explanation
    assert "family_name=Ng" in issue.explanation


def test_changed_fields_count_as_one_record_and_several_issues() -> None:
    actual = _record(family_name="Other", city="Elsewhere", middle_name="Q")
    result = compare_records((_record(),), (actual,), key_field="patient_ref")
    assert result.matching == 0
    assert result.changed == 1
    assert result.missing == 0
    assert [issue.field for issue in result.issues] == [
        "family_name",
        "middle_name",
        "city",
    ]
    middle = result.issues[1]
    assert middle.expected_value == NULL_VALUE
    assert middle.found_value == "Q"
    assert middle.check_id == "VFY-CHG-01"
    assert "Expected (null). Found Q." in middle.explanation
    assert result.changed == 1
    assert len(result.issues) == 3


def test_null_matches_null_and_empty_text_does_not() -> None:
    match = compare_records(
        (_record(middle_name=None),),
        (_record(middle_name=None),),
        key_field="patient_ref",
    )
    assert match.matching == 1
    changed = compare_records(
        (_record(middle_name=None),),
        (_record(middle_name=""),),
        key_field="patient_ref",
    )
    assert changed.changed == 1
    assert changed.issues[0].expected_value == NULL_VALUE
    assert changed.issues[0].found_value == ""


def test_input_order_does_not_change_the_findings() -> None:
    expected = (
        _record(patient_ref="PAT-2", family_name="Bee"),
        _record(patient_ref="PAT-1", family_name="Aye"),
    )
    actual = (
        _record(patient_ref="PAT-3"),
        _record(patient_ref="PAT-1", family_name="Changed"),
    )
    forward = compare_records(expected, actual, key_field="patient_ref")
    backward = compare_records(
        tuple(reversed(expected)), tuple(reversed(actual)), key_field="patient_ref"
    )
    assert forward == backward
    assert [issue.record_key for issue in forward.issues] == [
        "PAT-1",
        "PAT-2",
        "PAT-3",
    ]
    assert [issue.finding for issue in forward.issues] == [
        "changed",
        "missing",
        "unexpected",
    ]
    assert forward.matching == 0
    assert forward.changed == 1
    assert forward.missing == 1
    assert forward.unexpected == 1
    assert forward.expected_records == 2
    assert forward.target_records_found == 2


def test_a_duplicate_business_key_does_not_produce_findings() -> None:
    with pytest.raises(ComparisonError, match="more than one record"):
        compare_records(
            (_record(), _record(family_name="Other")),
            (_record(),),
            key_field="patient_ref",
        )


def test_a_blank_business_key_does_not_match_another_blank_key() -> None:
    with pytest.raises(ComparisonError, match="has no patient_ref"):
        compare_records(
            (_record(patient_ref=""),),
            (_record(patient_ref=""),),
            key_field="patient_ref",
        )


def test_reverification_keeps_the_note_and_does_not_duplicate() -> None:
    current = compare_records(
        (_record(),),
        (_record(family_name="Other"),),
        key_field="patient_ref",
    )
    stored = _stored(
        current.issues[0],
        id="iss-100",
        resolution="accepted",
        note="Asked the loader owner",
    )
    again = compare_records(
        (_record(),),
        (_record(family_name="Later"),),
        key_field="patient_ref",
    )
    plan = reconcile_findings((stored,), again.issues)
    assert plan.delete_ids == ()
    assert len(plan.writes) == 1
    write = plan.writes[0]
    assert write.id == "iss-100"
    assert write.obsolete is False
    assert write.resolution == "accepted"
    assert write.note == "Asked the loader owner"
    assert write.found_value == "Later"
    assert write.expected_value == "Ng"
    assert OBSOLETE_FINDING_SENTENCE not in write.explanation


def test_an_obsolete_note_is_kept_and_an_empty_finding_is_removed() -> None:
    missing = compare_records((_record(),), (), key_field="patient_ref").issues[0]
    changed = compare_records(
        (_record(patient_ref="PAT-2"),),
        (_record(patient_ref="PAT-2", city="Elsewhere"),),
        key_field="patient_ref",
    ).issues[0]
    kept = _stored(missing, id="iss-1", resolution="confirmed-defect", note="Still tracking")
    dropped = _stored(changed, id="iss-2", resolution="unreviewed", note="   ")
    plan = reconcile_findings((dropped, kept), ())
    assert plan.delete_ids == ("iss-2",)
    assert len(plan.writes) == 1
    assert plan.writes[0].id == "iss-1"
    assert plan.writes[0].obsolete is True
    assert plan.writes[0].note == "Still tracking"
    assert plan.writes[0].resolution == "confirmed-defect"
    assert plan.writes[0].explanation.endswith(OBSOLETE_FINDING_SENTENCE)
    second = reconcile_findings(
        (
            StoredVerificationFinding(
                id="iss-1",
                record_key=plan.writes[0].record_key,
                finding=plan.writes[0].finding,
                field=plan.writes[0].field,
                resolution=plan.writes[0].resolution,
                note=plan.writes[0].note,
                explanation=plan.writes[0].explanation,
                expected_value=plan.writes[0].expected_value,
                found_value=plan.writes[0].found_value,
                check_id=plan.writes[0].check_id,
                check_name=plan.writes[0].check_name,
                severity=plan.writes[0].severity,
            ),
        ),
        (),
    )
    assert second.writes[0].explanation.endswith(OBSOLETE_FINDING_SENTENCE)
    assert second.writes[0].explanation.count(OBSOLETE_FINDING_SENTENCE) == 1


def test_a_retained_finding_becomes_current_again_without_losing_the_note() -> None:
    issue = compare_records(
        (_record(),), (_record(city="Elsewhere"),), key_field="patient_ref"
    ).issues[0]
    stored = _stored(issue, resolution="accepted", note="Known drift", explanation=(
        f"old explanation {OBSOLETE_FINDING_SENTENCE}"
    ))
    plan = reconcile_findings((stored,), (issue,))
    assert plan.delete_ids == ()
    write = plan.writes[0]
    assert write.obsolete is False
    assert write.note == "Known drift"
    assert write.explanation == issue.explanation
    assert OBSOLETE_FINDING_SENTENCE not in write.explanation


def test_postgresql_dates_become_calendar_text() -> None:
    assert normalize_destination_value(None) is None
    assert normalize_destination_value(date(1984, 3, 2)) == "1984-03-02"
    assert normalize_destination_value(datetime(1984, 3, 2, 15, 4)) == "1984-03-02"
    assert normalize_destination_value("1984-03-02") == "1984-03-02"
    compared = compare_records(
        (_record(date_of_birth="1984-03-02"),),
        (_record(date_of_birth=normalize_destination_value(date(1984, 3, 2))),),
        key_field="patient_ref",
    )
    assert compared.matching == 1
