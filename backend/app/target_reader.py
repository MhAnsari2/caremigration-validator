"""Read-only destination reader for one migration run.

The comparison module does not import this module. A later external CSV
reader can return the same field pairs and be passed to comparison without
changing the finding rules. This reader is the PostgreSQL implementation.

Each call checks out a new pooled connection, begins a read-only transaction,
and selects one pre-provisioned destination table for the requested
``migration_run_id`` only. The SQL text comes from the destination catalog.
It does not receive the loader's connection. The connection is returned to
the pool writable, so a later load is not stuck read-only.

Date columns are returned as ``YYYY-MM-DD`` text. Null stays null.
"""

from datetime import date, datetime

from psycopg.rows import dict_row

from app.db import get_pool
from app.destination_contracts import PATIENTS, PhysicalDestination, physical_destination

# Column order is the patient-demographics v1 target contract order.
PATIENT_COLUMNS = PATIENTS.field_names

_READ_FAILED = (
    "The destination for this run could not be read. "
    "No verification issues were produced."
)


class TargetReadError(Exception):
    """The destination could not be read. Comparison did not run."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def read_destination(
    migration_run_id: str,
    table: str,
) -> tuple[tuple[tuple[str, str | None], ...], ...]:
    """Return this run's rows from the pre-provisioned table named by the contract."""
    if table == "patients":
        return read_patients(migration_run_id)
    spec = physical_destination(table)
    if spec is None:
        raise TargetReadError(_READ_FAILED)
    return _read(migration_run_id, spec)


def read_patients(
    migration_run_id: str,
) -> tuple[tuple[tuple[str, str | None], ...], ...]:
    """Return this run's patient rows on a fresh read-only connection."""
    return _read(migration_run_id, PATIENTS)


def normalize_destination_value(value: object) -> str | None:
    """Text for comparison. PostgreSQL dates become ``YYYY-MM-DD``."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        return value
    raise TargetReadError(_READ_FAILED)


def _read(
    migration_run_id: str,
    spec: PhysicalDestination,
) -> tuple[tuple[tuple[str, str | None], ...], ...]:
    if not isinstance(migration_run_id, str) or migration_run_id == "":
        raise TargetReadError(_READ_FAILED)
    try:
        with get_pool().connection() as conn:
            conn.row_factory = dict_row
            previous = conn.read_only
            conn.read_only = True
            try:
                with conn.transaction():
                    rows = conn.execute(spec.select_sql, (migration_run_id,)).fetchall()
            finally:
                conn.read_only = previous
    except TargetReadError:
        raise
    except Exception as error:
        raise TargetReadError(_READ_FAILED) from error
    try:
        return tuple(_values(row, spec.field_names) for row in rows)
    except TargetReadError:
        raise
    except Exception as error:
        raise TargetReadError(_READ_FAILED) from error


def _values(row: dict, columns: tuple[str, ...]) -> tuple[tuple[str, str | None], ...]:
    return tuple((name, normalize_destination_value(row[name])) for name in columns)
