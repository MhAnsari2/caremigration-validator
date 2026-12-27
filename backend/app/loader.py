"""Load already-built destination values.

The caller supplies records from an expectation snapshot it has already
checked. This module does not transform those records, open application
tables, or start a transaction. A destination constraint refusal becomes a
loading issue. Any other error propagates so the caller can roll the load back.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from app.destination import TargetConstraintRefusal

CHECK_ID = "LOAD-DB-01"
CHECK_NAME = "Target database refused the record"

Writer = Callable[[tuple[tuple[str, str | None], ...]], None]


@dataclass(frozen=True)
class LoadRecord:
    record_number: int
    source_line: int
    values: tuple[tuple[str, str | None], ...]


@dataclass(frozen=True)
class LoadingIssueDraft:
    record_number: int
    source_line: int
    record_key: str
    field: str
    database_constraint: str
    attempted_value: str
    check_id: str
    check_name: str
    explanation: str


@dataclass(frozen=True)
class LoadOutcome:
    loaded: int
    blocked: int
    issues: tuple[LoadingIssueDraft, ...]


def load_records(
    records: Sequence[LoadRecord],
    write: Writer,
    *,
    key_field: str = "patient_ref",
) -> LoadOutcome:
    """Write each record. Constraint refusals are kept. Other errors propagate.

    ``key_field`` is the destination contract's business key. It is used only
    to name a refused record. The default keeps the patient contract.
    """
    loaded = 0
    issues: list[LoadingIssueDraft] = []
    for record in records:
        try:
            write(record.values)
        except TargetConstraintRefusal as refusal:
            issues.append(_issue(record, refusal, key_field))
        else:
            loaded += 1
    return LoadOutcome(
        loaded=loaded,
        blocked=len(issues),
        issues=tuple(issues),
    )


def _issue(
    record: LoadRecord, refusal: TargetConstraintRefusal, key_field: str
) -> LoadingIssueDraft:
    record_key = _record_key(record, key_field)
    return LoadingIssueDraft(
        record_number=record.record_number,
        source_line=record.source_line,
        record_key=record_key,
        field=refusal.field,
        database_constraint=refusal.constraint,
        attempted_value=refusal.attempted_value,
        check_id=CHECK_ID,
        check_name=CHECK_NAME,
        explanation=(
            f"Record {record.record_number} on source line {record.source_line} "
            f"({record_key}) was refused by the destination constraint "
            f"{refusal.constraint} on {refusal.field}. "
            f"The attempted value was {refusal.attempted_value}. "
            "The record was already in the expectation snapshot, so this refusal "
            "is an anomaly. The snapshot was not changed."
        ),
    )


def _record_key(record: LoadRecord, key_field: str) -> str:
    for name, value in record.values:
        if name == key_field and value:
            return value
    return f"record-{record.record_number}"
