"""CSV ingestion tests. No database and no HTTP server."""

import pytest

from app.ingestion import IngestionLimits, IngestionRejected, ingest_csv
from app.profiles import patient_profile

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

LIMITS = IngestionLimits(max_file_size_bytes=1024 * 1024, max_rows=100)


def _csv(rows: list[tuple[str, ...]], header: tuple[str, ...] = FIELDS) -> bytes:
    lines = [",".join(header)]
    for row in rows:
        lines.append(",".join(row))
    return ("\n".join(lines) + "\n").encode("utf-8")


def _row(patient_ref: str = "PAT-9001", **overrides: str) -> tuple[str, ...]:
    values = {
        "patient_ref": patient_ref,
        "family_name": "Northgate",
        "given_name": "Ada",
        "middle_name": "",
        "date_of_birth": "1984-03-02",
        "administrative_sex": "F",
        "postal_code": "SYN-100",
        "city": "Example City",
        "phone_number": "000-000-0000",
    }
    values.update(overrides)
    return tuple(values[name] for name in FIELDS)


def _ingest(contents: bytes, limits: IngestionLimits = LIMITS):
    return ingest_csv(
        contents,
        field_names=FIELDS,
        profile_id="profile-patient-v1",
        profile_version="v1",
        limits=limits,
    )


def test_valid_csv_preserves_source_text_order_and_provenance() -> None:
    contents = _csv(
        [
            _row("PAT-9002", given_name="  Lin  ", administrative_sex="X"),
            _row(
                "PAT-9001",
                date_of_birth="1980-00-00",
                given_name="Alexandria-Constantina-Marie-Elisabeth",
            ),
        ]
    )
    ingested = _ingest(contents)
    assert ingested.profile_id == "profile-patient-v1"
    assert ingested.profile_version == "v1"
    assert ingested.byte_size == len(contents)
    assert ingested.headers == FIELDS
    assert [record.record_number for record in ingested.records] == [1, 2]
    assert [record.source_line for record in ingested.records] == [2, 3]
    assert ingested.records[0].field("patient_ref") == "PAT-9002"
    assert ingested.records[0].field("given_name") == "  Lin  "
    assert ingested.records[0].field("administrative_sex") == "X"
    assert ingested.records[1].field("date_of_birth") == "1980-00-00"
    assert (
        ingested.records[1].field("given_name")
        == "Alexandria-Constantina-Marie-Elisabeth"
    )
    assert ingested.records[0].values[2].column_index == 2


def test_parsing_is_deterministic_for_the_same_bytes() -> None:
    contents = _csv([_row("PAT-9002"), _row("PAT-9001")])
    assert _ingest(contents) == _ingest(contents)


def test_header_order_can_differ_and_quoted_text_is_kept() -> None:
    header = (
        "city",
        "patient_ref",
        "family_name",
        "given_name",
        "middle_name",
        "date_of_birth",
        "administrative_sex",
        "postal_code",
        "phone_number",
    )
    line = 'Example City,PAT-9001,"North, gate",Ada,,1984-03-02,F,SYN-100,000-000-0000'
    contents = (",".join(header) + "\n" + line + "\n").encode("utf-8")
    ingested = _ingest(contents)
    record = ingested.records[0]
    assert record.field("family_name") == "North, gate"
    assert record.field("patient_ref") == "PAT-9001"
    assert record.values[0].name == "city"
    assert record.values[0].column_index == 0
    assert record.values[1].name == "patient_ref"


def test_utf8_bom_and_crlf_do_not_change_the_records() -> None:
    body = _csv([_row()]).replace(b"\n", b"\r\n")
    ingested = _ingest(b"\xef\xbb\xbf" + body)
    assert len(ingested.records) == 1
    assert ingested.records[0].field("patient_ref") == "PAT-9001"
    assert ingested.records[0].source_line == 2


def test_quoted_newline_records_the_starting_line() -> None:
    header = ",".join(FIELDS)
    first = (
        'PAT-9001,"North\ngate",Ada,,1984-03-02,F,SYN-100,Example City,000-000-0000'
    )
    second = "PAT-9002,Okoro,Lin,,1986-01-09,M,SYN-204,Example City,000-000-0001"
    contents = f"{header}\n{first}\n{second}\n".encode("utf-8")
    ingested = _ingest(contents)
    assert ingested.records[0].source_line == 2
    assert ingested.records[0].field("family_name") == "North\ngate"
    assert ingested.records[1].source_line == 4
    assert ingested.records[1].record_number == 2


def test_file_size_and_row_count_boundaries() -> None:
    one = _csv([_row()])
    assert len(_ingest(one, IngestionLimits(len(one), 1)).records) == 1
    with pytest.raises(IngestionRejected) as too_big:
        _ingest(one, IngestionLimits(len(one) - 1, 10))
    assert too_big.value.code == "file_too_large"

    two = _csv([_row("PAT-9001"), _row("PAT-9002")])
    assert len(_ingest(two, IngestionLimits(len(two), 2)).records) == 2
    with pytest.raises(IngestionRejected) as too_many:
        _ingest(two, IngestionLimits(len(two), 1))
    assert too_many.value.code == "too_many_rows"
    assert "1 row limit" in too_many.value.message

    five_mb = 5 * 1024 * 1024
    with pytest.raises(IngestionRejected) as at_product_cap:
        _ingest(b"x" * (five_mb + 1), IngestionLimits(five_mb, 10))
    assert at_product_cap.value.code == "file_too_large"
    assert at_product_cap.value.message == (
        "The source file exceeds the 5 MB upload limit."
    )


def test_malformed_inputs_are_distinct() -> None:
    header = ",".join(FIELDS)
    cases = {
        "invalid_encoding": b"\xff\xfe" + header.encode("utf-8"),
        "empty_file": b"",
        "malformed_csv": f'{header}\n"PAT-9001,Northgate\n'.encode("utf-8"),
        "duplicate_header": _csv([_row()], header=FIELDS[:8] + ("patient_ref",)),
        "missing_header": _csv(
            [_row()[:8]],
            header=FIELDS[:8],
        ),
        "unexpected_header": _csv(
            [_row() + ("extra",)],
            header=FIELDS + ("nickname",),
        ),
        "inconsistent_columns": f"{header}\nPAT-9001,Northgate\n".encode("utf-8"),
    }
    cases["empty_file_whitespace"] = b" \n\n"
    cases["empty_header_only"] = (header + "\n").encode("utf-8")

    rejected: dict[str, IngestionRejected] = {}
    for name, contents in cases.items():
        with pytest.raises(IngestionRejected) as caught:
            _ingest(contents)
        rejected[name] = caught.value

    assert rejected["invalid_encoding"].code == "invalid_encoding"
    assert rejected["empty_file"].code == "empty_file"
    assert rejected["empty_file"].message == "The source file is empty."
    assert rejected["empty_file_whitespace"].code == "empty_file"
    assert rejected["empty_header_only"].code == "empty_file"
    assert "no records" in rejected["empty_header_only"].message
    assert rejected["malformed_csv"].code == "malformed_csv"
    assert rejected["duplicate_header"].code == "duplicate_header"
    assert "patient_ref" in rejected["duplicate_header"].message
    assert rejected["missing_header"].code == "missing_header"
    assert "phone_number" in rejected["missing_header"].message
    assert rejected["unexpected_header"].code == "unexpected_header"
    assert "nickname" in rejected["unexpected_header"].message
    assert rejected["inconsistent_columns"].code == "inconsistent_columns"
    assert rejected["inconsistent_columns"].message == (
        "Row 2 has 2 columns but the header declares 9 columns."
    )


def test_null_character_is_rejected_before_a_record_is_returned() -> None:
    header = ",".join(FIELDS)
    quoted = (
        'PAT-9001,"North\x00gate",Ada,,1984-03-02,F,SYN-100,Example City,000-000-0000'
    )
    contents = f"{header}\n{quoted}\n".encode("utf-8")
    with pytest.raises(IngestionRejected) as caught:
        _ingest(contents)
    assert caught.value.code == "null_character"
    assert caught.value.message == (
        "The source file contains a null character, which cannot be stored."
    )


def test_unicode_line_separators_do_not_split_csv_lines() -> None:
    separators = "\u2028\u2029\u0085\v\f\x1c\x1d\x1e"
    header = ",".join(FIELDS)
    quoted = (
        'PAT-9001,"North'
        + separators
        + 'gate",Ada,,1984-03-02,F,SYN-100,Example City,000-000-0000'
    )
    second = "PAT-9002,Okoro,Lin,,1986-01-09,M,SYN-204,Example City,000-000-0001"
    contents = f"{header}\n{quoted}\n{second}\n".encode("utf-8")
    ingested = _ingest(contents)
    assert ingested.records[0].field("family_name") == "North" + separators + "gate"
    assert ingested.records[0].source_line == 2
    assert ingested.records[1].source_line == 3
    assert ingested.records[1].field("patient_ref") == "PAT-9002"

    collapsed = f"{header}\u2028{','.join(_row())}\n".encode("utf-8")
    with pytest.raises(IngestionRejected) as caught:
        _ingest(collapsed)
    assert caught.value.code in {"duplicate_header", "unexpected_header", "missing_header"}


def test_a_short_row_past_the_row_cap_reports_the_column_error() -> None:
    header = ",".join(FIELDS)
    contents = f"{header}\n{','.join(_row())}\nPAT-9002\n".encode("utf-8")
    with pytest.raises(IngestionRejected) as caught:
        _ingest(contents, IngestionLimits(len(contents), 1))
    assert caught.value.code == "inconsistent_columns"


def test_surrounding_header_space_still_matches_the_profile() -> None:
    header = tuple(f" {name} " for name in FIELDS)
    ingested = _ingest(_csv([_row()], header=header))
    assert ingested.headers == FIELDS
    assert ingested.records[0].field("given_name") == "Ada"
    assert ingested.records[0].values[0].name == "patient_ref"


def test_ambiguous_headers_are_rejected_before_the_profile_check() -> None:
    contents = b"patient_ref,Patient_Ref\n1,2\n"
    with pytest.raises(IngestionRejected) as caught:
        _ingest(contents)
    assert caught.value.code == "ambiguous_header"
    assert "patient_ref" in caught.value.message
    assert "Patient_Ref" in caught.value.message


def test_an_empty_header_column_is_rejected() -> None:
    contents = b"patient_ref,\nA,B\n"
    with pytest.raises(IngestionRejected) as caught:
        _ingest(contents)
    assert caught.value.code == "missing_header"
    assert "empty header" in caught.value.message


def test_unexpected_header_is_reported_before_the_row_cap() -> None:
    header = FIELDS + ("nickname",)
    row = _row() + ("extra",)
    contents = _csv([row, row], header=header)
    with pytest.raises(IngestionRejected) as caught:
        _ingest(contents, IngestionLimits(len(contents), 1))
    assert caught.value.code == "unexpected_header"


def test_shipped_profile_columns_ingest_without_applying_target_rules() -> None:
    profile = patient_profile()
    contents = _csv([_row(administrative_sex="X", date_of_birth="32/13/1980")])
    ingested = ingest_csv(
        contents,
        field_names=profile.source_field_names,
        profile_id=profile.id,
        profile_version=profile.version,
        limits=LIMITS,
    )
    assert ingested.profile_version == "v1"
    assert ingested.records[0].field("administrative_sex") == "X"
    assert ingested.records[0].field("date_of_birth") == "32/13/1980"
