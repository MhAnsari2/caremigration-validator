"""Target-format validation. No database and no HTTP server."""

import ast
from pathlib import Path

from app.target_format import (
    ALLOWED_ID,
    DATE_ID,
    MAX_LENGTH_ID,
    REQUIRED_ID,
    OutputConstraint,
    validate_target_record,
)

CONSTRAINTS = (
    OutputConstraint("patient_ref", "text", True, 64, None),
    OutputConstraint("family_name", "text", True, 80, None),
    OutputConstraint("given_name", "text", True, 40, None),
    OutputConstraint("middle_name", "text", False, 40, None),
    OutputConstraint("date_of_birth", "date", True, None, None),
    OutputConstraint("administrative_sex", "text", True, None, ("F", "M", "U")),
    OutputConstraint("postal_code", "text", False, 16, None),
    OutputConstraint("city", "text", False, 80, None),
    OutputConstraint("phone_number", "text", False, 32, None),
)

VALID = {
    "patient_ref": "PAT-1",
    "family_name": "Ng",
    "given_name": "Ada",
    "middle_name": None,
    "date_of_birth": "1984-03-02",
    "administrative_sex": "F",
    "postal_code": None,
    "city": "Example City",
    "phone_number": None,
}


def test_validator_module_has_no_io_dependencies() -> None:
    source = Path(__file__).resolve().parents[1].joinpath("app", "target_format.py")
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
    assert "app.transform" not in modules
    assert "app.repository" not in modules
    assert "app.profiles" not in modules


def test_a_complete_record_passes_and_optional_blanks_are_allowed() -> None:
    assert validate_target_record(
        VALID,
        CONSTRAINTS,
        place="source record 1 (line 2)",
        source_values={name: "" for name in VALID},
    ) == ()


def test_required_maximum_length_allowed_values_and_dates_fail_closed() -> None:
    values = dict(VALID)
    values["family_name"] = None
    values["given_name"] = "A" * 41
    values["administrative_sex"] = "X"
    values["date_of_birth"] = "1984-02-31"
    values["city"] = "C" * 81
    failures = validate_target_record(
        values,
        CONSTRAINTS,
        place="source record 4 (line 9)",
        source_values={
            "family_name": "   ",
            "given_name": "A" * 41,
            "administrative_sex": "X",
            "date_of_birth": "1984-02-31",
            "city": "C" * 81,
        },
    )
    assert [item.check_id for item in failures] == [
        REQUIRED_ID,
        MAX_LENGTH_ID,
        DATE_ID,
        ALLOWED_ID,
        MAX_LENGTH_ID,
    ]
    assert [item.field for item in failures] == [
        "family_name",
        "given_name",
        "date_of_birth",
        "administrative_sex",
        "city",
    ]
    length = next(item for item in failures if item.field == "given_name")
    assert length.source_value == "A" * 41
    assert "was not shortened" in length.explanation
    assert length.output_constraint == "given_name maximum length 40"
    required = failures[0]
    assert required.source_value == "   "
    assert "no value was invented" in required.explanation
    sex = next(item for item in failures if item.field == "administrative_sex")
    assert sex.output_constraint == "administrative_sex is one of F, M, U"
    assert sex.source_value == "X"


def test_one_field_can_fail_length_and_allowed_values_together() -> None:
    failures = validate_target_record(
        {"code": "TOOLONG"},
        (OutputConstraint("code", "text", True, 3, ("OK",)),),
        place="source record 1 (line 2)",
        source_values={"code": "TOOLONG"},
    )
    assert [item.check_id for item in failures] == [MAX_LENGTH_ID, ALLOWED_ID]
    assert all(item.source_value == "TOOLONG" for item in failures)


def test_a_field_that_already_failed_transformation_is_not_reported_again() -> None:
    failures = validate_target_record(
        {},
        CONSTRAINTS,
        place="source record 1 (line 2)",
        source_values={"administrative_sex": "X", "family_name": "Ng"},
        skip_fields=frozenset({"administrative_sex"}),
    )
    assert [item.field for item in failures if item.field == "administrative_sex"] == []
    assert any(item.field == "given_name" and item.check_id == REQUIRED_ID for item in failures)
