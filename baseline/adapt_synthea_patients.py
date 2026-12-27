"""Copy a handcrafted Synthea-shaped patients.csv onto the v1 columns.

The source file uses Synthea patients.csv column names. It was written for
this repository. It is not an export produced by Synthea.

This script is separate from the application. It does not import the backend,
does not apply readiness or sex-code rules, and does not modify the original
file. Columns that the v1 profile cannot store are omitted. Middle name and
phone number have no source in this mapping, so those fields are left empty.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

TARGET_FIELDS = (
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

# Synthea patients.csv names used by this adapter. Other columns are ignored.
SOURCE_FIELDS = {
    "patient_ref": "Id",
    "family_name": "LAST",
    "given_name": "FIRST",
    "date_of_birth": "BIRTHDATE",
    "administrative_sex": "GENDER",
    "postal_code": "ZIP",
    "city": "CITY",
}


def adapt(contents: str) -> str:
    """Return v1 CSV text. Raises ValueError when a mapped header is absent."""
    reader = csv.DictReader(contents.splitlines())
    if reader.fieldnames is None:
        raise ValueError("The Synthea-shaped file has no header.")
    missing = [
        source
        for source in SOURCE_FIELDS.values()
        if source not in reader.fieldnames
    ]
    if missing:
        raise ValueError(
            "The Synthea-shaped file is missing "
            + ", ".join(missing)
            + "."
        )
    lines: list[str] = []
    writer_buffer: list[str] = lines
    # csv.writer needs a file-like object. A list collector keeps this pure.
    class _Collector:
        def write(self, text: str) -> int:
            writer_buffer.append(text)
            return len(text)

    writer = csv.writer(_Collector(), lineterminator="\n")
    writer.writerow(TARGET_FIELDS)
    for row in reader:
        writer.writerow(
            [
                row[SOURCE_FIELDS[name]] if name in SOURCE_FIELDS else ""
                for name in TARGET_FIELDS
            ]
        )
    return "".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        required=True,
        help="Adapted CSV path. Refuses to overwrite the source file.",
    )
    args = parser.parse_args(argv)
    source = args.source.resolve()
    output = args.output.resolve()
    if source == output:
        print("Refusing to overwrite the original Synthea-shaped file.", file=sys.stderr)
        return 2
    adapted = adapt(source.read_text(encoding="utf-8"))
    output.write_text(adapted, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
