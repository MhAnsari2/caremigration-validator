"""Pre-provisioned destination contracts.

Each entry is a controlled PostgreSQL table created by a versioned migration.
Profile files must match one of these definitions exactly. This module does
not open a database, build SQL from caller input, or execute statements.
The insert and select text below is fixed for each table.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class PhysicalField:
    name: str
    type_name: str
    required: bool
    max_length: int | None = None
    allowed_values: tuple[str, ...] | None = None


@dataclass(frozen=True)
class PhysicalDestination:
    table: str
    key_field: str
    fields: tuple[PhysicalField, ...]
    constraints: tuple[tuple[str, str], ...]
    date_fields: tuple[str, ...]
    insert_sql: str
    select_sql: str
    count_sql: str

    @property
    def field_names(self) -> tuple[str, ...]:
        return tuple(field.name for field in self.fields)

    def constraint_fields(self) -> dict[str, str]:
        return dict(self.constraints)


def _text(
    name: str,
    *,
    required: bool,
    max_length: int | None = None,
    allowed_values: tuple[str, ...] | None = None,
) -> PhysicalField:
    return PhysicalField(
        name=name,
        type_name="text",
        required=required,
        max_length=max_length,
        allowed_values=allowed_values,
    )


def _date(name: str, *, required: bool) -> PhysicalField:
    return PhysicalField(name=name, type_name="date", required=required)


_PATIENT_FIELDS = (
    _text("patient_ref", required=True, max_length=64),
    _text("family_name", required=True, max_length=80),
    _text("given_name", required=True, max_length=40),
    _text("middle_name", required=False, max_length=40),
    _date("date_of_birth", required=True),
    _text("administrative_sex", required=True, allowed_values=("F", "M", "U")),
    _text("postal_code", required=False, max_length=16),
    _text("city", required=False, max_length=80),
    _text("phone_number", required=False, max_length=32),
)

_FACILITY_FIELDS = (
    _text("facility_ref", required=True, max_length=64),
    _text("facility_name", required=True, max_length=120),
    _text("facility_type", required=True, allowed_values=("hospital", "clinic", "laboratory")),
    _text("city", required=False, max_length=80),
    _text("postal_code", required=False, max_length=16),
    _text("phone_number", required=False, max_length=32),
    _date("licensed_on", required=True),
)

PATIENTS = PhysicalDestination(
    table="patients",
    key_field="patient_ref",
    fields=_PATIENT_FIELDS,
    date_fields=("date_of_birth",),
    constraints=(
        ("patients_run_business_key", "patient_ref"),
        ("patients_migration_run_present", "migration_run_id"),
        ("patients_patient_ref_required", "patient_ref"),
        ("patients_patient_ref_length", "patient_ref"),
        ("patients_family_name_required", "family_name"),
        ("patients_family_name_length", "family_name"),
        ("patients_given_name_required", "given_name"),
        ("patients_given_name_length", "given_name"),
        ("patients_middle_name_length", "middle_name"),
        ("patients_date_of_birth_required", "date_of_birth"),
        ("patients_administrative_sex_required", "administrative_sex"),
        ("patients_administrative_sex_allowed", "administrative_sex"),
        ("patients_postal_code_length", "postal_code"),
        ("patients_city_length", "city"),
        ("patients_phone_number_length", "phone_number"),
    ),
    insert_sql="""
        INSERT INTO target.patients (
            migration_run_id, patient_ref, family_name, given_name, middle_name,
            date_of_birth, administrative_sex, postal_code, city, phone_number
        ) VALUES (
            %(migration_run_id)s, %(patient_ref)s, %(family_name)s, %(given_name)s,
            %(middle_name)s, %(date_of_birth)s, %(administrative_sex)s,
            %(postal_code)s, %(city)s, %(phone_number)s
        )
    """,
    select_sql="""
        SELECT patient_ref, family_name, given_name, middle_name,
               date_of_birth, administrative_sex, postal_code, city, phone_number
        FROM target.patients
        WHERE migration_run_id = %s
        ORDER BY patient_ref
    """,
    count_sql="""
        SELECT count(*) AS count
        FROM target.patients
        WHERE migration_run_id = %s
    """,
)

FACILITIES = PhysicalDestination(
    table="facilities",
    key_field="facility_ref",
    fields=_FACILITY_FIELDS,
    date_fields=("licensed_on",),
    constraints=(
        ("facilities_run_business_key", "facility_ref"),
        ("facilities_migration_run_present", "migration_run_id"),
        ("facilities_facility_ref_required", "facility_ref"),
        ("facilities_facility_ref_length", "facility_ref"),
        ("facilities_facility_name_required", "facility_name"),
        ("facilities_facility_name_length", "facility_name"),
        ("facilities_facility_type_required", "facility_type"),
        ("facilities_facility_type_allowed", "facility_type"),
        ("facilities_city_length", "city"),
        ("facilities_postal_code_length", "postal_code"),
        ("facilities_phone_number_length", "phone_number"),
        ("facilities_licensed_on_required", "licensed_on"),
    ),
    insert_sql="""
        INSERT INTO target.facilities (
            migration_run_id, facility_ref, facility_name, facility_type,
            city, postal_code, phone_number, licensed_on
        ) VALUES (
            %(migration_run_id)s, %(facility_ref)s, %(facility_name)s,
            %(facility_type)s, %(city)s, %(postal_code)s, %(phone_number)s,
            %(licensed_on)s
        )
    """,
    select_sql="""
        SELECT facility_ref, facility_name, facility_type, city, postal_code,
               phone_number, licensed_on
        FROM target.facilities
        WHERE migration_run_id = %s
        ORDER BY facility_ref
    """,
    count_sql="""
        SELECT count(*) AS count
        FROM target.facilities
        WHERE migration_run_id = %s
    """,
)

_BY_TABLE = {
    PATIENTS.table: PATIENTS,
    FACILITIES.table: FACILITIES,
}


def physical_destination(table: str) -> PhysicalDestination | None:
    """Return one pre-provisioned table, or None when the name is not supported."""
    return _BY_TABLE.get(table)


def physical_destinations() -> tuple[PhysicalDestination, ...]:
    return tuple(_BY_TABLE[name] for name in sorted(_BY_TABLE))
