"""Source-readiness tests. No database and no HTTP server."""

from dataclasses import replace

import pytest
from pydantic import ValidationError

from app.fixtures import RUNS
from app.models import MigrationMetrics, RunStatus
from app.profiles import patient_profile
from app.readiness import (
    BUSINESS_KEY_ID,
    DUPLICATE_KEY_ID,
    REQUIRED_VALUE_ID,
    SOURCE_DATE_ID,
    BusinessKeyRule,
    CalendarDateRule,
    ReadinessRules,
    evaluate_readiness,
)
from app.source_record import SourceRecord, SourceValue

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

DEFAULTS = {
    "patient_ref": "PAT-9001",
    "family_name": "Northgate",
    "given_name": "Ada",
    "middle_name": "",
    "date_of_birth": "1984-03-02",
    "administrative_sex": "F",
    "postal_code": "SYN-100",
    "city": "Example City",
    "phone_number": "000-000-0000",
}


def rules() -> ReadinessRules:
    return ReadinessRules(
        required_fields=(
            "family_name",
            "given_name",
            "date_of_birth",
            "administrative_sex",
        ),
        business_key=BusinessKeyRule(
            field="patient_ref",
            pattern=r"^[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*$",
            max_length=64,
        ),
        calendar_dates=(
            CalendarDateRule(field="date_of_birth", pattern="YYYY-MM-DD"),
        ),
    )


def rec(number: int, line: int | None = None, **overrides: str) -> SourceRecord:
    values = dict(DEFAULTS)
    values.update(overrides)
    return SourceRecord(
        record_number=number,
        source_line=number + 1 if line is None else line,
        values=tuple(
            SourceValue(name, values[name], index) for index, name in enumerate(FIELDS)
        ),
    )


def ids(result) -> list[tuple[str, str, str]]:
    return [(issue.check_id, issue.field, issue.source_value) for issue in result.issues]


def test_required_value_keeps_blank_and_whitespace_and_passes_a_padded_name() -> None:
    result = evaluate_readiness(
        (
            rec(1, family_name="", given_name="  Lin  "),
            rec(2, patient_ref="PAT-9002", administrative_sex=" \n "),
        ),
        rules(),
    )
    assert result.records_rejected == 2
    assert result.records_eligible == 0
    assert ids(result) == [
        (REQUIRED_VALUE_ID, "family_name", ""),
        (REQUIRED_VALUE_ID, "administrative_sex", " \n "),
    ]
    assert result.issues[0].record_key == "PAT-9001"
    assert result.issues[0].source_value == ""
    assert "original value was kept" in result.issues[0].explanation
    assert result.issues[0].severity == "high"
    assert all(issue.severity == "high" for issue in result.issues)


def test_business_key_rules_use_the_profile_pattern_and_length() -> None:
    short = replace(rules().business_key, max_length=4)
    configured = replace(rules(), business_key=short)
    result = evaluate_readiness(
        (
            rec(1, patient_ref=""),
            rec(2, patient_ref="   "),
            rec(3, patient_ref="AB"),
            rec(4, patient_ref="ABCDE"),
            rec(5, patient_ref="A B"),
        ),
        configured,
    )
    assert [issue.record_number for issue in result.issues] == [1, 2, 4, 5]
    assert [issue.check_id for issue in result.issues] == [BUSINESS_KEY_ID] * 4
    assert [issue.source_value for issue in result.issues] == ["", "   ", "ABCDE", "A B"]
    assert result.issues[0].record_key == "record-1"
    assert result.issues[1].record_key == "record-2"
    assert "at most 4 characters" in result.issues[2].explanation
    assert result.outcomes[2].eligible is True
    assert result.records_rejected == 4
    assert result.records_eligible == 1


def test_duplicate_keys_reject_every_copy_and_ignore_invalid_keys() -> None:
    result = evaluate_readiness(
        (
            rec(3, patient_ref="PAT-2"),
            rec(1, patient_ref="PAT-1"),
            rec(2, patient_ref="PAT-1"),
            rec(4, patient_ref="not a key"),
            rec(5, patient_ref="not a key"),
        ),
        rules(),
    )
    duplicates = [issue for issue in result.issues if issue.check_id == DUPLICATE_KEY_ID]
    assert [issue.record_number for issue in duplicates] == [1, 2]
    assert duplicates[0].source_value == "PAT-1"
    assert "one of 2 records" in duplicates[0].explanation
    assert "source record 2 (line 3)" in duplicates[0].explanation
    assert "source record 1 (line 2)" in duplicates[1].explanation
    assert "more copies are not listed" not in duplicates[0].explanation
    invalid = [issue for issue in result.issues if issue.check_id == BUSINESS_KEY_ID]
    assert [issue.record_number for issue in invalid] == [4, 5]
    assert result.records_rejected == 4
    assert result.records_eligible == 1
    assert [outcome.eligible for outcome in result.outcomes] == [
        False,
        False,
        True,
        False,
        False,
    ]


def test_duplicate_check_uses_the_configured_business_key_field() -> None:
    configured = replace(
        rules(),
        business_key=BusinessKeyRule(field="city", pattern=r"^[A-Z]+$", max_length=20),
    )
    result = evaluate_readiness(
        (
            rec(1, city="CITY", patient_ref="different"),
            rec(2, city="CITY", patient_ref="values"),
            rec(3, city="OTHER", patient_ref="still-pass"),
        ),
        configured,
    )
    assert ids(result) == [
        (DUPLICATE_KEY_ID, "city", "CITY"),
        (DUPLICATE_KEY_ID, "city", "CITY"),
    ]
    assert result.records_rejected == 2
    assert result.outcomes[2].eligible is True


def test_source_date_accepts_real_calendar_dates_only() -> None:
    result = evaluate_readiness(
        (
            rec(1, date_of_birth="2024-02-29"),
            rec(2, patient_ref="PAT-9002", date_of_birth="2023-02-29"),
            rec(3, patient_ref="PAT-9003", date_of_birth="1980-00-00"),
            rec(4, patient_ref="PAT-9004", date_of_birth="32/13/1980"),
            rec(5, patient_ref="PAT-9005", date_of_birth="1984-3-2"),
            rec(6, patient_ref="PAT-9006", date_of_birth="1984-03-02 "),
            rec(7, patient_ref="PAT-9007", date_of_birth=""),
        ),
        rules(),
    )
    assert result.outcomes[0].eligible is True
    dated = [issue for issue in result.issues if issue.check_id == SOURCE_DATE_ID]
    assert [issue.source_value for issue in dated] == [
        "2023-02-29",
        "1980-00-00",
        "32/13/1980",
        "1984-3-2",
        "1984-03-02 ",
    ]
    assert all(issue.field == "date_of_birth" for issue in dated)
    empty = [issue for issue in result.issues if issue.record_number == 7]
    assert [(issue.check_id, issue.field) for issue in empty] == [
        (REQUIRED_VALUE_ID, "date_of_birth")
    ]


def test_several_failures_on_one_record_count_as_one_rejection() -> None:
    result = evaluate_readiness(
        (
            rec(
                2,
                line=5,
                patient_ref="PAT-1",
                family_name="",
                date_of_birth="1980-00-00",
            ),
            rec(1, line=4, patient_ref="PAT-1"),
            rec(3, patient_ref="PAT-2", administrative_sex="X", given_name="  Lin  "),
        ),
        rules(),
    )
    assert result.records_read == 3
    assert result.records_rejected == 2
    assert result.records_eligible == 1
    assert len(result.issues) == 4
    assert [(issue.check_id, issue.field, issue.record_number) for issue in result.issues] == [
        (DUPLICATE_KEY_ID, "patient_ref", 1),
        (REQUIRED_VALUE_ID, "family_name", 2),
        (SOURCE_DATE_ID, "date_of_birth", 2),
        (DUPLICATE_KEY_ID, "patient_ref", 2),
    ]
    # Record 1 was supplied second. Issue order follows record number.
    assert result.issues[0].source_line == 4
    assert result.issues[0].source_value == "PAT-1"
    assert result.issues[1].source_value == ""
    assert result.issues[1].source_line == 5
    assert result.outcomes[2].eligible is True
    repeated = evaluate_readiness(
        (
            rec(3, patient_ref="PAT-2", administrative_sex="X", given_name="  Lin  "),
            rec(
                2,
                line=5,
                patient_ref="PAT-1",
                family_name="",
                date_of_birth="1980-00-00",
            ),
            rec(1, line=4, patient_ref="PAT-1"),
        ),
        rules(),
    )
    assert repeated == result


def test_values_that_need_transformation_are_not_readiness_rejections() -> None:
    long_name = "Alexandria-Constantina-Marie-Elisabeth"
    result = evaluate_readiness(
        (
            rec(
                1,
                given_name=f"  {long_name}  ",
                administrative_sex="X",
                middle_name="",
                postal_code="",
                phone_number="not-a-phone",
            ),
        ),
        patient_profile().readiness,
    )
    assert result.records_rejected == 0
    assert result.issues == ()
    assert result.outcomes[0].eligible is True


def test_all_valid_mixed_and_all_invalid_datasets() -> None:
    valid = evaluate_readiness(
        (rec(1), rec(2, patient_ref="PAT-9002", administrative_sex="female")),
        rules(),
    )
    assert valid.records_rejected == 0
    assert valid.records_eligible == 2
    assert valid.issues == ()

    mixed = evaluate_readiness(
        (rec(1), rec(2, patient_ref="PAT-9002", family_name="")),
        rules(),
    )
    assert mixed.records_read == 2
    assert mixed.records_rejected == 1
    assert mixed.records_eligible == 1
    assert [outcome.eligible for outcome in mixed.outcomes] == [True, False]

    invalid = evaluate_readiness(
        (
            rec(1, patient_ref=""),
            rec(2, patient_ref="PAT 2", family_name=" "),
        ),
        rules(),
    )
    assert invalid.records_eligible == 0
    assert invalid.records_rejected == invalid.records_read == 2
    assert len(invalid.issues) > invalid.records_rejected


def test_results_do_not_depend_on_input_order() -> None:
    records = (
        rec(2, patient_ref="PAT-2", date_of_birth="nope"),
        rec(1, patient_ref="PAT-1", family_name=""),
    )
    assert evaluate_readiness(records, rules()) == evaluate_readiness(
        tuple(reversed(records)), rules()
    )


def test_duplicate_explanations_stay_bounded_for_ten_thousand_copies() -> None:
    total = 10_000
    records = tuple(rec(number, patient_ref="PAT-1") for number in range(1, total + 1))
    result = evaluate_readiness(records, rules())
    assert result.records_read == total
    assert result.records_rejected == total
    assert result.records_eligible == 0
    assert len(result.issues) == total
    assert [outcome.record_number for outcome in result.outcomes] == list(range(1, total + 1))
    assert all(outcome.eligible is False for outcome in result.outcomes)
    assert [issue.record_number for issue in result.issues] == list(range(1, total + 1))
    assert {issue.check_id for issue in result.issues} == {DUPLICATE_KEY_ID}
    assert {issue.source_value for issue in result.issues} == {"PAT-1"}
    assert all(issue.explanation.count("source record") == 4 for issue in result.issues)
    assert all("one of 10000 records" in issue.explanation for issue in result.issues)
    assert all(len(issue.explanation) <= 450 for issue in result.issues)
    assert sum(len(issue.explanation) for issue in result.issues) < total * 450
    assert result.issues[0].explanation == (
        "patient_ref on source record 1 (line 2) is one of 10000 records with "
        "this business key. Other copies include source record 2 (line 3), "
        "source record 3 (line 4), and source record 4 (line 5). "
        "9996 more copies are not listed. Each business key can appear only "
        "once, so every copy is rejected and none are eligible for transformation."
    )
    assert result.issues[1].explanation == (
        "patient_ref on source record 2 (line 3) is one of 10000 records with "
        "this business key. Other copies include source record 1 (line 2), "
        "source record 3 (line 4), and source record 4 (line 5). "
        "9996 more copies are not listed. Each business key can appear only "
        "once, so every copy is rejected and none are eligible for transformation."
    )
    assert result.issues[-1].explanation == (
        "patient_ref on source record 10000 (line 10001) is one of 10000 records "
        "with this business key. Other copies include source record 1 (line 2), "
        "source record 2 (line 3), and source record 3 (line 4). "
        "9996 more copies are not listed. Each business key can appear only "
        "once, so every copy is rejected and none are eligible for transformation."
    )
    assert evaluate_readiness(tuple(reversed(records)), rules()) == result


def test_duplicate_record_numbers_and_unknown_date_patterns_are_refused() -> None:
    with pytest.raises(ValueError, match="unique"):
        evaluate_readiness((rec(1), rec(1, patient_ref="PAT-9002")), rules())
    configured = replace(
        rules(),
        calendar_dates=(CalendarDateRule(field="date_of_birth", pattern="DD/MM/YYYY"),),
    )
    with pytest.raises(ValueError, match="does not interpret"):
        evaluate_readiness((rec(1, date_of_birth="nope"),), configured)


def test_ready_status_requires_an_eligible_record() -> None:
    run = next(item for item in RUNS if item.status is RunStatus.READY_TO_MIGRATE)
    payload = run.model_dump()
    payload["metrics"] = MigrationMetrics(
        records_read=2,
        readiness_rejected=2,
        transformation_rejected=0,
        blocked_at_load=0,
        loaded=0,
    ).model_dump()
    with pytest.raises(ValidationError):
        type(run).model_validate(payload)
