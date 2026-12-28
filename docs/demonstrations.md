# Demonstration files

These CSV files are synthetic patient-demographics extracts. Uploading one
runs readiness, transformation, loading, and, after migration, verification.
They are specified here by hand. The outcomes are not copied from a pipeline
run, and the files are not the historical canned fixtures.

The canned fixtures are the runs inserted once at installation, such as
Cutover rehearsal 1, Cutover rehearsal 2, Cutover rehearsal 3, Readiness
rehearsal, Readiness blocked extract, and Target unreachable rehearsal. Those
runs replay a stored result. An upload of a file below is an uploaded source
file. The run list labels the two kinds.

The files are served with the application:

- `/demonstrations/successful-migration.csv`
- `/demonstrations/readiness-rejection.csv`
- `/demonstrations/transformation-rejection.csv`

Profile `profile-patient-v1`, version `v1`. Counts below use the count
invariant. One rejected record is one count, even when a later rule could
also have applied. Blocked at load is 0 for each file.

- [1,000 records with 20 deliberate errors](../frontend/public/demonstrations/patients-1000-mixed.csv)
- [10,000 valid records](../frontend/public/demonstrations/patients-10000-valid.csv)

See the [larger demo guide](benchmarks.md) for the error locations and measured results.

## Successful migration

`frontend/public/demonstrations/successful-migration.csv`

| Record | What the file contains | What the destination should hold |
| --- | --- | --- |
| PAT-8101 | Family name `Ng`, given name ` Mina ` with surrounding spaces, empty middle name, date `1988-04-12`, sex `F`, postal code `SYN-201`, city `Example City`, phone `000-000-8101` | Family name `Ng`, given name `Mina`, middle name null, date `1988-04-12`, sex `F`, postal code `SYN-201`, city `Example City`, phone `000-000-8101` |
| PAT-8102 | Family name `Okoye`, given name `Sam`, middle name `Lee`, date `1979-11-03`, sex `male`, postal code ` SYN-202 ` with surrounding spaces, city `Example City`, phone `000-000-8102` | Family name `Okoye`, given name `Sam`, middle name `Lee`, date `1979-11-03`, sex `M`, postal code `SYN-202`, city `Example City`, phone `000-000-8102` |

`male` is one of the v1 spellings that becomes `M`. Surrounding spaces on a
trimmed field are removed. An empty optional middle name becomes null.

| | |
| --- | --- |
| Status after upload | `ready-to-migrate` |
| Records read | 2 |
| Readiness rejected | 0 |
| Issues after upload | none |
| Status after migration | `migrated` |
| Transformation rejected | 0 |
| Blocked at load | 0 |
| Loaded | 2 |
| Verification | `passed`, expected 2, found 2, matching 2, missing 0, unexpected 0, changed 0 |

## Readiness rejection

`frontend/public/demonstrations/readiness-rejection.csv`

| Record | Source value that fails | Rule |
| --- | --- | --- |
| PAT-8201 | `family_name` is empty | `RDY-REQ-01` |
| PAT-8202 | `date_of_birth` is `1990-02-31` | `RDY-FMT-01` |
| `PAT 8203` | `patient_ref` contains a space, so it does not match the business-key pattern | `RDY-KEY-01` |
| PAT-8204 | The same business key is on the Chen row and the Diaz row | `RDY-DUP-01` on both rows |

| | |
| --- | --- |
| Status after upload | `readiness-blocked` |
| Records read | 5 |
| Readiness rejected | 5 |
| Transformation rejected | 0 |
| Blocked at load | 0 |
| Loaded | 0 |
| Migration | refused, and the destination has no rows for the run |

## Transformation rejection

`frontend/public/demonstrations/transformation-rejection.csv`

Every row is fit for readiness. Two cannot produce a valid target value.

| Record | Source value that fails | Rule | Result |
| --- | --- | --- | --- |
| PAT-8301 | `administrative_sex` is `X`, which has no v1 mapping | `TRN-MAP-01` | Rejected at transformation. `X` is kept as the source value and is not replaced. |
| PAT-8302 | `given_name` is 41 `A` characters. The target maximum is 40 | `OUT-LEN-01` | Rejected at transformation. The name is not shortened. |
| PAT-8303 | Sex `Unknown`, given name `Priya`, family name `Shah`, empty middle name, date `1975-12-01`, postal code `SYN-403`, city `Example City`, phone `000-000-8303` | none | Loaded. Sex becomes `U`. Middle name is null. The other values are unchanged. |

| | |
| --- | --- |
| Status after upload | `ready-to-migrate` |
| Records read | 3 |
| Readiness rejected | 0 |
| Status after migration | `migrated` |
| Transformation rejected | 2 |
| Blocked at load | 0 |
| Loaded | 1 |
| Verification | `passed`, expected 1, found 1, matching 1, missing 0, unexpected 0, changed 0 |

`backend/tests/test_demonstration_files.py` uploads these files and compares
the API result and `target.patients` with the tables above.
