"""Independent expectations for generated scale extracts.

The hand-specified ward and Synthea scenarios live in the fixture files and
in the Stage 14 test. This module only builds larger deterministic files and
states what the documented v1 rules should do to them. It does not import the
application.
"""

from __future__ import annotations

import csv
import io
from datetime import date, timedelta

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

SURNAMES = ("Ng", "Okoye", "Shah", "Ibarra", "Berg", "Okeke", "Nguyen", "Diaz")
GIVENS = ("Mina", "Sam", "Priya", "Nora", "Eli", "Ife", "An", "Rosa")
SEX_CYCLE = ("F", "M", "U", "female", "male", "unknown", "Female", "Male")
SEX_MAP = {
    "F": "F",
    "M": "M",
    "U": "U",
    "female": "F",
    "male": "M",
    "unknown": "U",
    "Female": "F",
    "Male": "M",
}


def scale_rows(count: int) -> list[dict[str, str]]:
    """Build `count` valid synthetic rows. Every tenth given name has spaces."""
    if count < 1:
        raise ValueError("count must be positive.")
    start = date(1970, 1, 1)
    rows: list[dict[str, str]] = []
    for index in range(1, count + 1):
        given = GIVENS[(index - 1) % len(GIVENS)]
        if index % 10 == 0:
            given = f" {given} "
        rows.append(
            {
                "patient_ref": f"SYN-{index:05d}",
                "family_name": SURNAMES[(index - 1) % len(SURNAMES)],
                "given_name": given,
                "middle_name": "" if index % 4 == 0 else "Lee",
                "date_of_birth": (start + timedelta(days=index)).isoformat(),
                "administrative_sex": SEX_CYCLE[(index - 1) % len(SEX_CYCLE)],
                "postal_code": f"S{index:04d}",
                "city": "Example City",
                "phone_number": f"000-000-{index:04d}",
            }
        )
    return rows


def expected_loaded_row(row: dict[str, str]) -> dict[str, str | None]:
    """Apply the documented v1 trim and sex map. These rows are all eligible."""
    sex = SEX_MAP[row["administrative_sex"].strip()]

    def trimmed(name: str) -> str | None:
        text = row[name].strip()
        return text or None

    return {
        "patient_ref": row["patient_ref"],
        "family_name": row["family_name"].strip(),
        "given_name": row["given_name"].strip(),
        "middle_name": trimmed("middle_name"),
        "date_of_birth": row["date_of_birth"],
        "administrative_sex": sex,
        "postal_code": row["postal_code"].strip(),
        "city": row["city"].strip(),
        "phone_number": trimmed("phone_number"),
    }


def render_csv(rows: list[dict[str, str]]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def mixed_rows() -> list[dict[str, str]]:
    """Five groups of 200, with four distinct failures per group."""
    rows = scale_rows(1_000)
    for offset in range(0, 1_000, 200):
        rows[offset]["family_name"] = ""
        rows[offset + 1]["date_of_birth"] = "1990-02-31"
        rows[offset + 2]["administrative_sex"] = "X"
        rows[offset + 3]["given_name"] = "A" * 41
    return rows
