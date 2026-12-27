# How a migration is checked

The React client and FastAPI service share one API for Guided and Professional
views. The backend runs as one process in the Compose application container.
PostgreSQL stores runs, configuration revisions, issues and simulated destination
records. The [SQL migrations](../backend/app/migrations/) define the schema.

## From source to destination

1. [Discovery](../backend/app/discovery.py) and [mapping](../backend/app/mapping.py)
   connect source headers to a profile. Review ambiguous mappings before loading.
2. [Readiness](../backend/app/readiness.py) checks source records.
   [Transformation](../backend/app/transformation.py) converts accepted values
   to the destination format. Each stage can reject a record.
3. The [expectation snapshot](../backend/app/expectation.py) preserves the
   transformed values and profile and engine versions. A content hash lets
   the application check whether the saved expectation changed.
4. The [loader](../backend/app/loader.py) writes eligible records to a
   simulated target. Every input record has one outcome.

**Records read = readiness rejects + transformation rejects + blocked at load + loaded.**

A record may have several issues. Counting issues as rejected records would
overstate failures.

## Why verification is separate

The [target reader](../backend/app/target_reader.py) opens a separate read-only
transaction for the run. The [comparison module](../backend/app/comparison.py)
matches destination values against the saved expectation by business key.
An [exported CSV](../backend/app/external_target.py) can supply the destination
side of the comparison instead.

A successful comparison means the destination matched the saved expectation.
It cannot prove that the original mapping or transformation rule was correct.
The [baseline fixtures](../baseline/README.md) and [demo outcomes](demonstrations.md)
provide independent examples for testing those rules. A run can pass
verification even when some source records were rejected earlier.
