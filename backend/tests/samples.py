"""Synthetic patient-demographics CSV bytes for API tests."""

from app.profiles import patient_profile

FIELDS = patient_profile().source_field_names


def patient_row(patient_ref: str = "PAT-9001", **overrides: str) -> tuple[str, ...]:
    values = {
        "patient_ref": patient_ref,
        "family_name": "Northgate",
        "given_name": "Ada",
        "middle_name": "",
        "date_of_birth": "1984-03-02",
        "administrative_sex": "F",
        "postal_code": "SYN-100",
        "city": "Example City",
        "phone_number": "000-000-0000",
    }
    values.update(overrides)
    return tuple(values[name] for name in FIELDS)


def patient_csv(*rows: tuple[str, ...]) -> bytes:
    chosen = rows or (patient_row(),)
    lines = [",".join(FIELDS)]
    for row in chosen:
        lines.append(",".join(row))
    return ("\n".join(lines) + "\n").encode("utf-8")


def csv_upload(name: str = "legacy-patients.csv", body: bytes | None = None):
    payload = patient_csv() if body is None else body
    return {"source": (name, payload, "text/csv")}
