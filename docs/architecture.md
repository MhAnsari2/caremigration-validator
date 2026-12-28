# How CareMigration checks a migration

[Back to the demo](../README.md) · [Expected sample results](demonstrations.md)

A migration answers two questions. **Coverage** asks how many source records loaded. **Verification** asks whether the destination contains the expected records and field values. A run can have low coverage and still pass verification.

## Runtime

Docker Compose starts an application container and PostgreSQL. FastAPI serves the built React client and the API on the same origin. Guided and Professional views share the same run. The application applies [versioned SQL migrations](../backend/app/migrations/) at startup and seeds the initial stored examples once.

The backend is a modular monolith. [API routes](../backend/app/api.py) handle requests, [operations](../backend/app/operations.py) coordinate stages and transactions, and the [repository](../backend/app/repository.py) persists run state. Keeping these operations in one service lets the loader commit destination writes and run status together.

## An uploaded record's path

```mermaid
flowchart TD
    CSV[Source CSV] --> Map[Column mapping]
    Map --> Ready[Readiness checks]
    Ready -->|Eligible| Convert[Transform to destination format]
    Ready -->|Rejected| Review[Issue review]
    Convert -->|Rejected| Review
    Convert -->|Valid| Expected[Saved expectation]
    Expected --> Load[Load records]
    Load -->|Blocked| Review
    Load --> Target[(PostgreSQL destination)]
    Target --> Reader[Read-only query]
    Reader --> Compare[Compare by business key]
    Expected --> Compare
    Export[External CSV export] -->|Alternative input| Compare
    Compare -->|Differences| Review
```

| Stage | Responsibility | Code |
| --- | --- | --- |
| Map | Match source headers to the selected profile while retaining source column information. | [Discovery](../backend/app/discovery.py), [mapping](../backend/app/mapping.py) |
| Check | Identify invalid records before conversion. A duplicate key can invalidate both records. | [Readiness](../backend/app/readiness.py) |
| Convert | Apply profile-specific rules and check target constraints. Keep valid transformed values with the profile and engine versions. | [Transformation](../backend/app/transformation.py), [expectation](../backend/app/expectation.py) |
| Load | Write the prepared values through the destination adapter. Track records refused by target constraints separately. | [Loader](../backend/app/loader.py), [destination](../backend/app/destination.py) |
| Verify | Compare expected and observed records by business key. Report missing, unexpected and changed records. | [Target reader](../backend/app/target_reader.py), [comparison](../backend/app/comparison.py) |

### Count records once

After migration, each source record belongs to one outcome.

**Read = rejected at readiness + rejected during transformation + blocked at load + loaded**

In the [three-record example](../frontend/public/demonstrations/transformation-rejection.csv), the count is **3 = 0 + 2 + 0 + 1**. Only the third record reaches the expectation snapshot. Its source value `Unknown` becomes `U`. The verifier finds that record and matches it, so coverage is 1/3 and verification is 1/1.

A single changed record can produce several field findings. Summing findings would overstate the number of affected records. See the [count tests](../backend/tests/test_invariant.py).

### Keep the expectation separate from the destination

The application saves transformed records **before loading**. A row refused by the destination can therefore remain expected and appear as missing. Deriving the expectation from successful inserts would hide this failure.

Verification checks the stored content hash and reads the destination for this run through a separate read-only transaction. It never reruns the transformer. An unreadable destination is a failed check, distinct from a completed comparison that found differences.

A match cannot establish that the mapping itself was correct. If the transformer consistently writes an incorrect value to both the expectation and destination, comparison alone will miss it. The [demo tests](../backend/tests/test_demonstration_files.py) compare against independently specified values.

## Failures, retries and review

| Situation | Behaviour | Evidence |
| --- | --- | --- |
| Two migration requests overlap | A row lock serializes requests for the same run. A second request cannot import the run twice. | [Loading tests](../backend/tests/test_loading_api.py) |
| An unexpected write fails | The transaction rolls back destination writes and status changes together. | [Loading tests](../backend/tests/test_loading_api.py) |
| Verification runs again | Matching findings retain review notes. Resolved discrepancies with review history can be distinguished from current findings. | [Verification tests](../backend/tests/test_verification_api.py) |
| An external export cannot be compared | The failed attempt is recorded. The previous completed comparison, saved expectation and destination remain intact. | [External comparison tests](../backend/tests/test_external_comparison.py) |
| An analyst corrects a value | A review note records a decision. A correction draft can create a separate revised run, preserving the original source and outcome. | [Correction tests](../backend/tests/test_source_corrections.py) |

## Reproduce the checks

The [CI workflow](../.github/workflows/ci.yml) lists the pinned tool versions and installation commands. The frontend job runs `npm ci`, `npm test`, `npm run lint` and `npm run build` inside `frontend/`. The Compose job uploads a synthetic file over HTTP and confirms that the verified result survives app container recreation.

The backend suite runs `python -m pytest` inside `backend/` against a disposable PostgreSQL instance. The [setup script](../backend/scripts/prepare_isolated_databases.py) separates the application and test roles. The [test guard](../backend/tests/db_guard.py) checks isolation before tests replace rows. Use only a dedicated test instance for this setup.
