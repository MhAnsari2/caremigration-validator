"""Target-format checks for one transformed record.

This module checks values against an output contract. It does not trim, map,
or invent values, and it does not open a database or call HTTP. The same
values and constraints always produce the same failures.

A missing optional value is valid. A missing required value is a failure.
Text that is too long is a failure and is not shortened. A value outside the
allowed set is a failure and is not replaced. A date must already be a
calendar date in ``YYYY-MM-DD`` form.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

REQUIRED_ID = "OUT-REQ-01"
REQUIRED_NAME = "Required target value is missing"
MAX_LENGTH_ID = "OUT-LEN-01"
MAX_LENGTH_NAME = "Value exceeds the maximum length"
ALLOWED_ID = "OUT-VAL-01"
ALLOWED_NAME = "Value is not allowed"
DATE_ID = "OUT-DATE-01"
DATE_NAME = "Value is not a target calendar date"
DATE_REPRESENTATION = "YYYY-MM-DD"
CHECK_COUNT = 4
_ISO_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True)
class OutputConstraint:
    name: str
    type_name: str
    required: bool
    max_length: int | None = None
    allowed_values: tuple[str, ...] | None = None


@dataclass(frozen=True)
class FormatFailure:
    field: str
    check_id: str
    check_name: str
    explanation: str
    source_value: str
    output_constraint: str


def validate_target_record(
    values: Mapping[str, str | None],
    constraints: Sequence[OutputConstraint],
    *,
    place: str,
    source_values: Mapping[str, str],
    skip_fields: frozenset[str] = frozenset(),
) -> tuple[FormatFailure, ...]:
    """Check ``values`` in constraint order.

    ``skip_fields`` already failed while producing a target value. Those
    fields are not reported again as missing or disallowed. ``source_values``
    are the original source texts stored on each new failure.
    """
    names = [item.name for item in constraints]
    if len(names) != len(set(names)):
        raise ValueError("output constraints must name each field once")
    failures: list[FormatFailure] = []
    for constraint in constraints:
        if constraint.name in skip_fields:
            continue
        failures.extend(
            _check_field(
                constraint,
                values.get(constraint.name),
                place=place,
                source_value=source_values.get(constraint.name, ""),
            )
        )
    return tuple(failures)


def _check_field(
    constraint: OutputConstraint,
    value: str | None,
    *,
    place: str,
    source_value: str,
) -> list[FormatFailure]:
    if value is None or value == "":
        if not constraint.required:
            return []
        return [
            FormatFailure(
                field=constraint.name,
                check_id=REQUIRED_ID,
                check_name=REQUIRED_NAME,
                explanation=(
                    f"{constraint.name} on {place} has no target value. This "
                    "target field is required, and no value was invented."
                ),
                source_value=source_value,
                output_constraint=f"{constraint.name} is required",
            )
        ]
    if constraint.type_name == "date":
        if _is_calendar_date(value):
            return []
        return [
            FormatFailure(
                field=constraint.name,
                check_id=DATE_ID,
                check_name=DATE_NAME,
                explanation=(
                    f"{constraint.name} on {place} is not a calendar date in "
                    f"{DATE_REPRESENTATION} form. The value was not rewritten."
                ),
                source_value=source_value,
                output_constraint=(
                    f"{constraint.name} is a calendar date represented as "
                    f"{DATE_REPRESENTATION}"
                ),
            )
        ]
    if constraint.type_name != "text":
        raise ValueError(
            f"Unsupported output type {constraint.type_name!r} for "
            f"'{constraint.name}'."
        )
    failures: list[FormatFailure] = []
    if constraint.max_length is not None and len(value) > constraint.max_length:
        failures.append(
            FormatFailure(
                field=constraint.name,
                check_id=MAX_LENGTH_ID,
                check_name=MAX_LENGTH_NAME,
                explanation=(
                    f"{constraint.name} on {place} is {len(value)} characters. "
                    f"The target maximum is {constraint.max_length}. The value "
                    "was not shortened."
                ),
                source_value=source_value,
                output_constraint=(
                    f"{constraint.name} maximum length {constraint.max_length}"
                ),
            )
        )
    if (
        constraint.allowed_values is not None
        and value not in constraint.allowed_values
    ):
        listed = ", ".join(constraint.allowed_values)
        failures.append(
            FormatFailure(
                field=constraint.name,
                check_id=ALLOWED_ID,
                check_name=ALLOWED_NAME,
                explanation=(
                    f"{constraint.name} on {place} is not an allowed target "
                    f"value ({listed}). The original value was kept."
                ),
                source_value=source_value,
                output_constraint=f"{constraint.name} is one of {listed}",
            )
        )
    return failures


def _is_calendar_date(value: str) -> bool:
    if _ISO_DAY.fullmatch(value) is None:
        return False
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return False
    return parsed.isoformat() == value
