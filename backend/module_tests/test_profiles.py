"""Profile-file tests. No database and no HTTP server."""

import json
from pathlib import Path

import pytest

from app.profiles import (
    ProfileDefinitionError,
    load_profile_document,
    load_registry,
    shipped_profiles,
)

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


def _document() -> dict:
    return {
        "id": "profile-patient-v1",
        "name": "Patient demographics",
        "version": "v1",
        "entity": "Patient",
        "key_field": "patient_ref",
        "input_contract": "UTF-8 CSV columns: " + ", ".join(FIELDS),
        "output_contract": "target.patients columns: " + ", ".join(FIELDS),
        "readiness_check_count": 4,
        "output_check_count": 4,
        "readiness": {
            "required_fields": [
                "family_name",
                "given_name",
                "date_of_birth",
                "administrative_sex",
            ],
            "business_key": {
                "field": "patient_ref",
                "pattern": "^[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*$",
                "max_length": 64,
            },
            "source_formats": [
                {
                    "field": "date_of_birth",
                    "form": "calendar_date",
                    "pattern": "YYYY-MM-DD",
                }
            ],
        },
        "source_contract": {
            "format": "csv",
            "encoding": "utf-8",
            "fields": [{"name": name} for name in FIELDS            ],
        },
        "transformation": {
            "fields": [
                {"name": "patient_ref", "operation": "copy"},
                {"name": "family_name", "operation": "trim"},
                {"name": "given_name", "operation": "trim"},
                {"name": "middle_name", "operation": "trim"},
                {
                    "name": "date_of_birth",
                    "operation": "calendar_date",
                    "representation": "YYYY-MM-DD",
                },
                {
                    "name": "administrative_sex",
                    "operation": "map",
                    "entries": [
                        {"from": "F", "to": "F"},
                        {"from": "female", "to": "F"},
                    ],
                },
                {"name": "postal_code", "operation": "trim"},
                {"name": "city", "operation": "trim"},
                {"name": "phone_number", "operation": "trim"},
            ]
        },
        "target_contract": {
            "schema": "target",
            "table": "patients",
            "fields": [
                {"name": "patient_ref", "type": "text", "required": True, "max_length": 64},
                {"name": "family_name", "type": "text", "required": True, "max_length": 80},
                {"name": "given_name", "type": "text", "required": True, "max_length": 40},
                {"name": "middle_name", "type": "text", "required": False, "max_length": 40},
                {"name": "date_of_birth", "type": "date", "required": True},
                {
                    "name": "administrative_sex",
                    "type": "text",
                    "required": True,
                    "allowed_values": ["F", "M", "U"],
                },
                {"name": "postal_code", "type": "text", "required": False, "max_length": 16},
                {"name": "city", "type": "text", "required": False, "max_length": 80},
                {"name": "phone_number", "type": "text", "required": False, "max_length": 32},
            ],
        },
    }


def test_shipped_patient_profile_is_versioned_and_explicit() -> None:
    profiles = {profile.id: profile for profile in shipped_profiles()}
    assert set(profiles) == {"profile-patient-v1", "profile-facility-v1"}
    profile = profiles["profile-patient-v1"]
    assert profile.id == "profile-patient-v1"
    assert profile.version == "v1"
    assert profile.entity == "Patient"
    assert profile.key_field == "patient_ref"
    assert profile.source_field_names == FIELDS
    assert tuple(field.name for field in profile.target_fields) == FIELDS
    assert profile.target_schema == "target"
    assert profile.target_table == "patients"
    assert profile.readiness_check_count == 4
    assert profile.output_check_count == 4
    sex_rule = profile.transformation[5]
    assert sex_rule.field == "administrative_sex"
    assert ("X", "U") not in {(entry.source, entry.target) for entry in sex_rule.entries}
    assert ("female", "F") in {(entry.source, entry.target) for entry in sex_rule.entries}
    assert profile.transformation[0].field == "patient_ref"
    assert profile.readiness.required_fields == (
        "family_name",
        "given_name",
        "date_of_birth",
        "administrative_sex",
    )
    assert profile.readiness.business_key.field == "patient_ref"
    assert profile.readiness.business_key.max_length == 64
    assert profile.readiness.calendar_dates[0].field == "date_of_birth"
    assert profile.readiness.calendar_dates[0].pattern == "YYYY-MM-DD"
    assert profile.input_contract == "UTF-8 CSV columns: " + ", ".join(FIELDS)
    sex = next(field for field in profile.target_fields if field.name == "administrative_sex")
    assert sex.allowed_values == ("F", "M", "U")
    given = next(field for field in profile.target_fields if field.name == "given_name")
    assert given.max_length == 40
    born = next(field for field in profile.target_fields if field.name == "date_of_birth")
    assert born.type_name == "date"
    assert born.required is True
    facility = profiles["profile-facility-v1"]
    assert facility.version == "v1"
    assert facility.entity == "Healthcare facility"
    assert facility.key_field == "facility_ref"
    assert facility.target_table == "facilities"
    assert facility.target_schema == "target"
    kind = next(field for field in facility.target_fields if field.name == "facility_type")
    assert kind.allowed_values == ("hospital", "clinic", "laboratory")
    licensed = next(field for field in facility.target_fields if field.name == "licensed_on")
    assert licensed.type_name == "date"
    assert licensed.required is True
    city = next(field for field in facility.target_fields if field.name == "city")
    assert city.required is False
    assert city.max_length == 80


def test_a_contract_that_disagrees_with_the_physical_table_is_refused() -> None:
    longer = _document()
    longer["target_contract"]["fields"][1]["max_length"] = 81
    with pytest.raises(ProfileDefinitionError, match="pre-provisioned table"):
        load_profile_document(longer, source_name="sample.json")
    unknown = _document()
    unknown["target_contract"]["table"] = "wards"
    unknown["key_field"] = "patient_ref"
    with pytest.raises(ProfileDefinitionError, match="not a pre-provisioned destination"):
        load_profile_document(unknown, source_name="sample.json")


def test_valid_document_keeps_target_constraints() -> None:
    profile = load_profile_document(_document(), source_name="sample.json")
    assert profile.id == "profile-patient-v1"
    assert profile.version == "v1"
    assert profile.source_field_names == FIELDS


@pytest.mark.parametrize(
    "mutate",
    [
        lambda body: body.pop("version"),
        lambda body: body.__setitem__("extra", True),
        lambda body: body.__setitem__("version", "  "),
        lambda body: body.__setitem__("readiness_check_count", -1),
        lambda body: body.__setitem__("readiness_check_count", True),
        lambda body: body["source_contract"].__setitem__("format", "xlsx"),
        lambda body: body["source_contract"].__setitem__("encoding", "latin-1"),
        lambda body: body["source_contract"].__setitem__("fields", []),
        lambda body: body["source_contract"]["fields"].append({"name": "patient_ref"}),
        lambda body: body["source_contract"]["fields"][0].__setitem__("name", "PatientRef"),
        lambda body: body.__setitem__("key_field", "nickname"),
        lambda body: body["target_contract"].__setitem__("schema", "public"),
        lambda body: body["target_contract"]["fields"][0].__setitem__("required", False),
        lambda body: body["target_contract"]["fields"][4].__setitem__("max_length", 10),
        lambda body: body["target_contract"]["fields"][5].__setitem__("allowed_values", []),
        lambda body: body["target_contract"]["fields"][5].__setitem__(
            "allowed_values", ["F", "F"]
        ),
        lambda body: body["target_contract"]["fields"][0].__setitem__("type", "integer"),
    ],
)
def test_invalid_profile_documents_are_refused(mutate) -> None:
    body = _document()
    mutate(body)
    with pytest.raises(ProfileDefinitionError) as caught:
        load_profile_document(body, source_name="sample.json")
    assert caught.value.message


def test_registry_refuses_duplicate_tables_and_invalid_json(tmp_path: Path) -> None:
    first = _document()
    second = _document()
    second["id"] = "profile-patient-v2"
    (tmp_path / "a.json").write_text(json.dumps(first), encoding="utf-8")
    (tmp_path / "b.json").write_text(json.dumps(second), encoding="utf-8")
    with pytest.raises(ProfileDefinitionError, match="destination table"):
        load_registry(tmp_path)

    second["version"] = "v2"
    (tmp_path / "b.json").write_text(json.dumps(second), encoding="utf-8")
    with pytest.raises(ProfileDefinitionError, match="destination table"):
        load_registry(tmp_path)

    second["id"] = first["id"]
    (tmp_path / "b.json").write_text(json.dumps(second), encoding="utf-8")
    with pytest.raises(ProfileDefinitionError, match="Profile ids must be unique"):
        load_registry(tmp_path)

    (tmp_path / "b.json").unlink()
    (tmp_path / "c.json").write_text("{", encoding="utf-8")
    with pytest.raises(ProfileDefinitionError, match="not valid JSON"):
        load_registry(tmp_path)


@pytest.mark.parametrize(
    ("mutate", "fragment"),
    [
        (lambda body: body.pop("readiness"), "missing readiness"),
        (
            lambda body: body["readiness"]["required_fields"].append("patient_ref"),
            "must not include the business key",
        ),
        (
            lambda body: body["readiness"]["required_fields"].append("not_a_field"),
            "unknown source field",
        ),
        (
            lambda body: body["readiness"]["business_key"].__setitem__(
                "pattern", "^($"
            ),
            "not a valid regular expression",
        ),
        (
            lambda body: body["readiness"]["business_key"].__setitem__("pattern", ".*"),
            "must not match an empty value",
        ),
        (
            lambda body: body["readiness"]["business_key"].__setitem__("max_length", 0),
            "max_length",
        ),
        (
            lambda body: body["readiness"]["source_formats"][0].__setitem__(
                "form", "target_enum"
            ),
            "calendar_date",
        ),
        (
            lambda body: body["readiness"]["source_formats"][0].__setitem__(
                "pattern", "DD/MM/YYYY"
            ),
            "YYYY-MM-DD",
        ),
        (lambda body: body.__setitem__("readiness_check_count", 0), "must be 4"),
        (lambda body: body.__setitem__("output_check_count", 0), "output_check_count must be 4"),
        (
            lambda body: body["transformation"]["fields"][1].__setitem__("operation", "copy"),
            "can copy only",
        ),
        (
            lambda body: body["transformation"]["fields"][0].__setitem__("operation", "trim"),
            "must copy the business key",
        ),
        (
            lambda body: body["transformation"]["fields"][5]["entries"].append(
                {"from": "X", "to": "X"}
            ),
            "not an allowed target value",
        ),
        (
            lambda body: body["transformation"]["fields"][4].__setitem__(
                "representation", "DD/MM/YYYY"
            ),
            "YYYY-MM-DD",
        ),
        (
            lambda body: body["transformation"].__setitem__("engine", "rules"),
            "unknown fields",
        ),
    ],
)
def test_readiness_parameters_are_refused_when_inconsistent(mutate, fragment) -> None:
    body = _document()
    mutate(body)
    with pytest.raises(ProfileDefinitionError, match=fragment):
        load_profile_document(body, source_name="sample.json")


def test_transformation_rule_must_name_an_existing_source_field() -> None:
    body = _document()
    body["source_contract"]["fields"] = [
        field
        for field in body["source_contract"]["fields"]
        if field["name"] != "city"
    ]
    with pytest.raises(ProfileDefinitionError, match="unknown source field 'city'"):
        load_profile_document(body, source_name="sample.json")


def test_empty_registry_directory_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ProfileDefinitionError, match="No profile files"):
        load_registry(tmp_path)
