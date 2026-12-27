"""Source discovery tests. No database and no HTTP server."""

from pathlib import Path

import pytest

from app.discovery import MAX_DISCOVERY_COLUMNS, SUGGESTION, discover_csv
from app.fixtures import MAX_FILE_SIZE_BYTES, MAX_ROWS
from app.ingestion import IngestionLimits, IngestionRejected, ingest_csv
from app.profiles import patient_profile

LIMITS = IngestionLimits(max_file_size_bytes=1024 * 1024, max_rows=100)
DEMONSTRATIONS = (
    Path(__file__).resolve().parents[2] / "frontend" / "public" / "demonstrations"
)
FIELDS = patient_profile().source_field_names


def _discover(contents: bytes, limits: IngestionLimits = LIMITS):
    return discover_csv(contents, limits=limits)


def test_unfamiliar_headers_keep_raw_values_and_provenance() -> None:
    contents = (
        "MRN,Last Name,Visit\n"
        "A-1,Ng,1988-04-12\n"
        "A-2,\"North\ngate\",1979-11-03\n"
    ).encode("utf-8")
    found = _discover(contents)
    assert found.headers == ("MRN", "Last Name", "Visit")
    assert found.original_headers == ("MRN", "Last Name", "Visit")
    assert found.record_count == 2
    assert found.preview_truncated is False
    assert found.sample_rows[0].record_number == 1
    assert found.sample_rows[0].source_line == 2
    assert found.sample_rows[0].values == ("A-1", "Ng", "1988-04-12")
    assert found.sample_rows[1].source_line == 3
    assert found.sample_rows[1].values[1] == "North\ngate"
    visit = found.columns[2]
    assert visit.observed_type == "date"
    assert visit.suggestion == SUGGESTION
    assert visit.non_empty_count == 2
    assert visit.empty_count == 0
    assert found.columns[0].observed_type == "text"


def test_original_header_text_is_kept_beside_the_normalized_name() -> None:
    contents = b" MRN ,Last Name, Visit \nA-1,Ng,1988-04-12\n"
    found = _discover(contents)
    assert found.headers == ("MRN", "Last Name", "Visit")
    assert found.original_headers == (" MRN ", "Last Name", " Visit ")
    assert found.columns[0].name == "MRN"
    assert found.columns[0].original_name == " MRN "
    assert found.columns[2].original_name == " Visit "
    profile = patient_profile()
    padded = ",".join(f" {name} " for name in profile.source_field_names)
    row = ",".join("x" for _ in profile.source_field_names)
    ingested = ingest_csv(
        f"{padded}\n{row}\n".encode("utf-8"),
        field_names=profile.source_field_names,
        profile_id=profile.id,
        profile_version=profile.version,
        limits=LIMITS,
    )
    assert ingested.headers == profile.source_field_names


def test_spaced_headers_keep_duplicate_and_ambiguity_checks() -> None:
    cases = {
        "duplicate_header": b"MRN, MRN \n1,2\n",
        "ambiguous_header": b" MRN ,mrn\n1,2\n",
        "missing_header": b" ,Visit\n1,2\n",
    }
    for code, contents in cases.items():
        with pytest.raises(IngestionRejected) as caught:
            _discover(contents)
        assert caught.value.code == code


def test_discovery_column_count_is_bounded() -> None:
    def wide(count: int) -> bytes:
        names = [f"c{index}" for index in range(count)]
        values = ["1" for _ in names]
        return (",".join(names) + "\n" + ",".join(values) + "\n").encode("utf-8")

    accepted = _discover(wide(MAX_DISCOVERY_COLUMNS))
    assert len(accepted.headers) == MAX_DISCOVERY_COLUMNS
    assert accepted.original_headers == accepted.headers
    assert accepted.record_count == 1
    assert accepted.columns[0].name == "c0"
    assert accepted.columns[-1].name == f"c{MAX_DISCOVERY_COLUMNS - 1}"

    with pytest.raises(IngestionRejected) as too_wide:
        _discover(wide(MAX_DISCOVERY_COLUMNS + 1))
    assert too_wide.value.code == "too_many_columns"
    assert str(MAX_DISCOVERY_COLUMNS) in too_wide.value.message
    assert str(MAX_DISCOVERY_COLUMNS + 1) in too_wide.value.message

    profile = patient_profile()
    names = list(profile.source_field_names) + [
        f"extra{index}" for index in range(MAX_DISCOVERY_COLUMNS)
    ]
    compatible = (
        ",".join(names) + "\n" + ",".join("x" for _ in names) + "\n"
    ).encode("utf-8")
    with pytest.raises(IngestionRejected) as discovered:
        _discover(compatible)
    assert discovered.value.code == "too_many_columns"
    with pytest.raises(IngestionRejected) as ingested:
        ingest_csv(
            compatible,
            field_names=profile.source_field_names,
            profile_id=profile.id,
            profile_version=profile.version,
            limits=LIMITS,
        )
    assert ingested.value.code == "unexpected_header"
    assert "Discovery accepts" not in ingested.value.message


def test_discovery_uses_the_same_records_as_profile_ingest() -> None:
    contents = (DEMONSTRATIONS / "successful-migration.csv").read_bytes()
    profile = patient_profile()
    found = _discover(contents)
    ingested = ingest_csv(
        contents,
        field_names=profile.source_field_names,
        profile_id=profile.id,
        profile_version=profile.version,
        limits=LIMITS,
    )
    assert found.headers == ingested.headers
    assert found.record_count == len(ingested.records)
    assert found.sample_rows[0].values[2] == " Mina "
    assert found.sample_rows[0].source_line == ingested.records[0].source_line
    assert found.sample_rows[1].values[5] == "male"
    sex = found.columns[found.headers.index("administrative_sex")]
    assert sex.observed_type == "text"
    born = found.columns[found.headers.index("date_of_birth")]
    assert born.observed_type == "date"


def test_observed_types_are_suggestions_from_values() -> None:
    contents = (
        "whole,mixed,flag,blank,label\n"
        "4,1,yes, ,Ada\n"
        "007,2.50,NO, ,Ada\n"
    ).encode("utf-8")
    found = _discover(contents)
    kinds = {column.name: column.observed_type for column in found.columns}
    assert kinds == {
        "whole": "integer",
        "mixed": "decimal",
        "flag": "boolean",
        "blank": "empty",
        "label": "text",
    }
    whole = found.columns[0]
    assert whole.examples == ("4", "007")
    assert whole.distinct_count == 2
    assert whole.max_length == 3
    blank = found.columns[3]
    assert blank.empty_count == 2
    assert blank.non_empty_count == 0
    assert blank.distinct_count == 1
    assert blank.examples == ()
    assert all(column.suggestion == SUGGESTION for column in found.columns)


def test_an_invalid_calendar_date_is_not_called_a_date() -> None:
    contents = b"born\n1988-04-12\n1980-00-00\n"
    found = _discover(contents)
    assert found.columns[0].observed_type == "text"


def test_preview_is_bounded_and_statistics_cover_every_row() -> None:
    lines = ["code"] + [str(index) for index in range(1, 11)]
    found = _discover(("\n".join(lines) + "\n").encode("utf-8"))
    assert found.record_count == 10
    assert len(found.sample_rows) == found.sample_row_limit == 8
    assert found.preview_truncated is True
    assert found.columns[0].non_empty_count == 10
    assert found.columns[0].examples == ("1", "2", "3", "4", "5")
    assert found.example_limit == 5


def test_malformed_duplicate_ambiguous_and_empty_headers_are_rejected() -> None:
    cases = {
        "malformed_csv": b'code\n"unterminated\n',
        "duplicate_header": b"code,code\n1,2\n",
        "ambiguous_header": b"Code,code\n1,2\n",
        "missing_header": b"code,\n1,2\n",
        "inconsistent_columns": b"code,label\nonly-one\n",
        "invalid_encoding": b"\xff\xfe",
        "empty_file": b"",
        "null_character": b"code\nA\x00B\n",
    }
    for code, contents in cases.items():
        with pytest.raises(IngestionRejected) as caught:
            _discover(contents)
        assert caught.value.code == code


def test_product_size_and_row_limits() -> None:
    limits = IngestionLimits(MAX_FILE_SIZE_BYTES, MAX_ROWS)
    rows = "".join(f"{index}\n" for index in range(MAX_ROWS))
    accepted = _discover(f"code\n{rows}".encode("utf-8"), limits)
    assert accepted.record_count == MAX_ROWS
    with pytest.raises(IngestionRejected) as too_many:
        _discover(f"code\n{rows}overflow\n".encode("utf-8"), limits)
    assert too_many.value.code == "too_many_rows"
    assert str(MAX_ROWS) in too_many.value.message

    five_mb = 5 * 1024 * 1024
    assert five_mb == MAX_FILE_SIZE_BYTES
    with pytest.raises(IngestionRejected) as too_big:
        _discover(b"x" * (five_mb + 1), IngestionLimits(five_mb, 10))
    assert too_big.value.code == "file_too_large"
    assert too_big.value.message == "The source file exceeds the 5 MB upload limit."


def test_sample_files_discover_without_applying_readiness_rules() -> None:
    readiness = (DEMONSTRATIONS / "readiness-rejection.csv").read_bytes()
    found = _discover(readiness)
    assert found.headers == FIELDS
    assert found.record_count == 5
    born = found.columns[found.headers.index("date_of_birth")]
    assert "1990-02-31" in born.examples
    assert born.observed_type == "text"
