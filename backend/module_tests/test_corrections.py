"""Source corrections stay explicit and do not invent a replacement."""

from app.corrections import (
    CorrectionRejected,
    ProposedCorrection,
    StaleCorrection,
    apply_corrections,
    canonical_revised_json,
    content_hash,
    match_correction_records,
)
from app.source_record import SourceRecord, SourceValue


def _record(number: int, given: str) -> SourceRecord:
    return SourceRecord(
        record_number=number,
        source_line=number + 1,
        values=(
            SourceValue("patient_ref", f"PAT-{number}", 0),
            SourceValue("given_name", given, 1),
        ),
    )


def _proposal(**overrides: object) -> ProposedCorrection:
    values = {
        "record_number": 2,
        "field_name": "given_name",
        "original_value": "",
        "corrected_value": "Ada",
        "reason": "The given name was left blank.",
    }
    values.update(overrides)
    return ProposedCorrection(**values)  # type: ignore[arg-type]


def test_apply_replaces_only_the_named_cell() -> None:
    records = (_record(1, "Mina"), _record(2, ""))
    revised, applied = apply_corrections(records, (_proposal(),))
    assert records[1].field("given_name") == ""
    assert revised[0] == records[0]
    assert revised[1].field("given_name") == "Ada"
    assert revised[1].record_number == 2
    assert revised[1].source_line == 3
    assert applied[0].original_value == ""
    assert applied[0].source_line == 3


def test_hash_depends_on_the_corrected_value_and_the_reason() -> None:
    records = (_record(1, "Mina"),)
    revised, applied = apply_corrections(
        records,
        (
            _proposal(
                record_number=1,
                original_value="Mina",
                corrected_value="Mina S",
                reason="Record the full given name.",
            ),
        ),
    )
    first = content_hash(canonical_revised_json("run-1", 1, revised, applied))
    again = content_hash(canonical_revised_json("run-1", 1, revised, applied))
    assert first == again
    other, other_applied = apply_corrections(
        records,
        (
            _proposal(
                record_number=1,
                original_value="Mina",
                corrected_value="Mina S",
                reason="A different reason.",
            ),
        ),
    )
    assert content_hash(canonical_revised_json("run-1", 1, other, other_applied)) != first


def test_stale_original_is_separate_from_an_invalid_proposal() -> None:
    records = (_record(2, ""),)
    try:
        apply_corrections(records, (_proposal(original_value="old"),))
    except StaleCorrection as error:
        assert "stored as (empty)" in error.message
    else:
        raise AssertionError("expected a stale correction")
    try:
        apply_corrections(records, (_proposal(corrected_value=""),))
    except CorrectionRejected as error:
        assert "already (empty)" in error.message
    else:
        raise AssertionError("expected an invalid correction")
    try:
        apply_corrections(records, (_proposal(reason="  "),))
    except CorrectionRejected as error:
        assert "reason" in error.message
    else:
        raise AssertionError("expected a missing reason")


def test_an_empty_replacement_is_a_real_correction() -> None:
    records = (_record(1, "Mina"),)
    revised, applied = apply_corrections(
        records,
        (
            _proposal(
                record_number=1,
                original_value="Mina",
                corrected_value="",
                reason="Clear the given name and let readiness decide.",
            ),
        ),
    )
    assert revised[0].field("given_name") == ""
    assert applied[0].corrected_value == ""
    assert records[0].field("given_name") == "Mina"


def _keyed(number: int, key: str) -> SourceRecord:
    return SourceRecord(
        record_number=number,
        source_line=number + 1,
        values=(SourceValue("patient_ref", key, 0),),
    )


def test_a_business_key_named_record_1_is_not_a_row_number() -> None:
    records = (_keyed(1, "PAT-1"), _keyed(2, "record-1"))
    found = match_correction_records(
        records, key_column="patient_ref", record_key="record-1"
    )
    assert found.ambiguous is False
    assert [record.record_number for record in found.records] == [2]


def test_a_blank_key_and_a_real_record_1_key_are_not_collapsed() -> None:
    records = (_keyed(1, ""), _keyed(2, "record-1"))
    found = match_correction_records(
        records, key_column="patient_ref", record_key="record-1"
    )
    assert found.ambiguous is True
    assert found.records == ()


def test_a_blank_business_key_still_uses_its_stored_row() -> None:
    records = (_keyed(1, ""), _keyed(2, "PAT-2"))
    found = match_correction_records(
        records, key_column="patient_ref", record_key="record-1"
    )
    assert found.ambiguous is False
    assert [record.record_number for record in found.records] == [1]


def test_stored_provenance_selects_the_recorded_row() -> None:
    records = (_keyed(1, ""), _keyed(2, "record-1"))
    found = match_correction_records(
        records,
        key_column="patient_ref",
        record_key="record-1",
        record_number=2,
        source_line=3,
    )
    assert found.ambiguous is False
    assert [record.record_number for record in found.records] == [2]
    missing = match_correction_records(
        records,
        key_column="patient_ref",
        record_key="record-1",
        record_number=9,
        source_line=9,
    )
    assert missing.ambiguous is False
    assert missing.records == ()


def test_duplicate_keys_stay_unselected_without_provenance() -> None:
    records = (_keyed(1, "PAT-1"), _keyed(2, "PAT-1"))
    found = match_correction_records(
        records, key_column="patient_ref", record_key="PAT-1"
    )
    assert found.ambiguous is False
    assert [record.record_number for record in found.records] == [1, 2]
    chosen = match_correction_records(
        records,
        key_column="patient_ref",
        record_key="PAT-1",
        record_number=2,
        source_line=3,
    )
    assert [record.record_number for record in chosen.records] == [2]


def test_unknown_field_and_duplicate_cells_are_rejected() -> None:
    records = (_record(2, ""),)
    try:
        apply_corrections(records, (_proposal(field_name="not_a_field"),))
    except CorrectionRejected as error:
        assert "no stored source field" in error.message
    else:
        raise AssertionError("expected an unknown field")
    try:
        apply_corrections(records, (_proposal(), _proposal()))
    except CorrectionRejected as error:
        assert "more than once" in error.message
    else:
        raise AssertionError("expected a duplicate")
