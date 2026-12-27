"""Write path for the simulated destinations.

This module inserts rows into a pre-provisioned target table. It does not
transform records, read application tables, or decide whether a run may load.
The table name is a lookup into the destination catalog. The SQL text comes
from that catalog and is not assembled from caller input. A constraint
refusal is reported and does not abort the surrounding transaction. Any other
database error propagates so the caller can roll the load back.
"""

from collections.abc import Mapping, Sequence

from psycopg.errors import (
    CheckViolation,
    DatetimeFieldOverflow,
    InvalidDatetimeFormat,
    NotNullViolation,
    UniqueViolation,
)

from app.destination_contracts import (
    PATIENTS,
    PhysicalDestination,
    physical_destination,
)

# Column order is the patient-demographics v1 target contract order.
PATIENT_FIELDS = PATIENTS.field_names


class TargetConstraintRefusal(Exception):
    """One destination row was refused by a constraint. Other rows can continue."""

    def __init__(self, *, constraint: str, field: str, attempted_value: str) -> None:
        super().__init__(f"{constraint} refused {field}")
        self.constraint = constraint
        self.field = field
        self.attempted_value = attempted_value


def count_for_run(conn, table: str, migration_run_id: str) -> int:
    """How many destination rows already belong to this run on `table`."""
    if table == "patients":
        return count_patients(conn, migration_run_id)
    spec = _require_table(table)
    return _count(conn, spec, migration_run_id)


def count_patients(conn, migration_run_id: str) -> int:
    """How many patient destination rows already belong to this run."""
    return _count(conn, PATIENTS, migration_run_id)


def insert_for_run(
    conn,
    table: str,
    migration_run_id: str,
    values: Sequence[tuple[str, str | None]],
) -> None:
    """Insert one row into the pre-provisioned table named by the contract."""
    if table == "patients":
        insert_patient(conn, migration_run_id, values)
        return
    spec = _require_table(table)
    _insert(conn, spec, migration_run_id, values)


def insert_patient(
    conn,
    migration_run_id: str,
    values: Sequence[tuple[str, str | None]],
) -> None:
    """Insert one patient. A constraint refusal leaves the surrounding transaction open."""
    _insert(conn, PATIENTS, migration_run_id, values)


def clear_patients(conn) -> None:
    """Remove every simulated patient row.

    The test reset calls this so a later run id cannot collide with a row left
    by an earlier test. Loading never removes or replaces a destination row.
    """
    conn.execute("TRUNCATE TABLE target.patients")


def clear_destinations(conn) -> None:
    """Remove every simulated destination row from each pre-provisioned table.

    The test reset calls this. Loading never removes or replaces a destination row.
    """
    clear_patients(conn)
    conn.execute("TRUNCATE TABLE target.facilities")


def _require_table(table: str) -> PhysicalDestination:
    spec = physical_destination(table)
    if spec is None:
        raise ValueError(f"unsupported destination table {table}")
    return spec


def _count(conn, spec: PhysicalDestination, migration_run_id: str) -> int:
    row = conn.execute(spec.count_sql, (migration_run_id,)).fetchone()
    return int(row["count"])


def _insert(
    conn,
    spec: PhysicalDestination,
    migration_run_id: str,
    values: Sequence[tuple[str, str | None]],
) -> None:
    names = tuple(name for name, _value in values)
    if names != spec.field_names:
        raise ValueError(f"destination values do not match target.{spec.table} columns")
    payload: dict[str, str | None] = {name: value for name, value in values}
    for name, value in payload.items():
        if value is not None and not isinstance(value, str):
            raise ValueError("destination values must be strings or null")
    payload["migration_run_id"] = migration_run_id
    try:
        with conn.transaction():
            conn.execute(spec.insert_sql, payload)
    except (
        CheckViolation,
        UniqueViolation,
        NotNullViolation,
        InvalidDatetimeFormat,
        DatetimeFieldOverflow,
    ) as error:
        refusal = _recognized_refusal(error, payload, spec)
        if refusal is None:
            raise
        raise refusal from error


def _recognized_refusal(
    error: Exception,
    payload: Mapping[str, str | None],
    spec: PhysicalDestination,
) -> TargetConstraintRefusal | None:
    """Return a refusal only when the field and constraint are identifiable."""
    diag = getattr(error, "diag", None)
    if diag is None:
        return None
    constraint = (diag.constraint_name or "").strip()
    column = (diag.column_name or "").strip()
    known_fields = spec.field_names
    if isinstance(error, (InvalidDatetimeFormat, DatetimeFieldOverflow)):
        field = _date_field(error, payload, spec)
        if field is None:
            return None
        # The cast is not a named constraint. The message identifies the date type.
        return _refusal(constraint="date", field=field, payload=payload)
    if isinstance(error, NotNullViolation):
        if column not in known_fields and column != "migration_run_id":
            return None
        return _refusal(constraint=constraint or "not-null", field=column, payload=payload)
    field = spec.constraint_fields().get(constraint, "")
    if not constraint or not field:
        return None
    return _refusal(constraint=constraint, field=field, payload=payload)


def _date_field(
    error: Exception,
    payload: Mapping[str, str | None],
    spec: PhysicalDestination,
) -> str | None:
    """The date column this error refused, when the server message identifies it."""
    diag = error.diag
    column = (diag.column_name or "").strip()
    date_fields = spec.date_fields
    if column in date_fields:
        return column
    message = diag.message_primary or ""
    if "type date" not in message and "date/time field" not in message:
        return None
    quoted = _quoted_input(message)
    if quoted is None:
        return None
    matches = [name for name in date_fields if payload.get(name) == quoted]
    if len(matches) == 1:
        return matches[0]
    return None


def _quoted_input(message: str) -> str | None:
    """The input PostgreSQL quotes at the end of a date-conversion message."""
    marker = ': "'
    start = message.rfind(marker)
    if start < 0 or not message.endswith('"'):
        return None
    return message[start + len(marker) : -1].replace('""', '"')


def _refusal(
    *, constraint: str, field: str, payload: Mapping[str, str | None]
) -> TargetConstraintRefusal:
    attempted = payload.get(field)
    return TargetConstraintRefusal(
        constraint=constraint,
        field=field,
        attempted_value="null" if attempted is None else attempted,
    )
