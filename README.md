# CareMigration Validator

Rehearse a healthcare CSV migration locally. See which records reached PostgreSQL, trace rejected values to the source file, and check the destination against a saved expectation.

**Can verification pass when only one of three records was imported?** Yes. In this example, two records failed conversion. The remaining record reached the destination and matched every expected field. The summary shows both results so an analyst can see what still needs attention.

![Guided summary showing one record imported, two excluded and one expected record matched](docs/screenshots/verified.png)

## Reproduce this result

Use Docker with Compose v2. Run these commands from a terminal with Git installed.

```sh
git clone https://github.com/MhAnsari2/caremigration-validator.git
cd caremigration-validator
docker compose up --build
```

1. Open [CareMigration](http://127.0.0.1:8080) in **Guided** mode and select **Start a new migration**.
2. Name the run, keep **Patient demographics v1**, and choose [transformation-rejection.csv](frontend/public/demonstrations/transformation-rejection.csv) from the cloned repository.
3. Select **Check data**. All three records pass the source checks.
4. Select **Convert and import**, then **Verify results**. One record loads and matches. Two fail conversion.
5. Open **Review excluded records**, switch to **Professional**, and open `PAT-8301`. Its source value `X` has no mapping in this profile. The second exclusion is a 41-character given name in a field that allows 40.

![Professional exception explorer showing the original value X and the profile rule for PAT-8301](docs/screenshots/detail.png)

A review decision records your assessment. To try a different source value, save a correction draft and create a revised migration. The original run stays available for comparison.

## Larger runs

Download a CSV below or choose it under **Sample files** in the app. Use the same patient profile and steps as above.

| Synthetic CSV | Readiness rejects | Conversion rejects | Loaded and matched | Median time |
| --- | ---: | ---: | ---: | ---: |
| [1,000 records with errors](frontend/public/demonstrations/patients-1000-mixed.csv) | 10 | 10 | 980 | 0.919 s |
| [10,000 valid records](frontend/public/demonstrations/patients-10000-valid.csv) | 0 | 0 | 10,000 | 9.045 s |

In the mixed run, **98% imported** and **100% of expected records matched**. Open the issue list to see which records were excluded and why.

Times cover upload and readiness, migration and verification across three local trials per file using FastAPI TestClient and PostgreSQL. Browser and network time are excluded. See the [benchmark method and results](docs/benchmarks.md) for timings, limits and reproduction steps.

## Other small examples

| Synthetic CSV | Read | Excluded | Loaded | Verification |
| --- | ---: | ---: | ---: | --- |
| [Successful migration](frontend/public/demonstrations/successful-migration.csv) | 2 | 0 | 2 | Both match |
| [Readiness rejection](frontend/public/demonstrations/readiness-rejection.csv) | 5 | 5 | 0 | Import blocked |
| [Transformation rejection](frontend/public/demonstrations/transformation-rejection.csv) | 3 | 2 | 1 | One matches |

The [demo guide](docs/demonstrations.md) lists expected field values and rule IDs. The initial workspace also contains **stored tests** that replay saved outcomes. Upload a CSV to exercise the actual pipeline.

<details>
<summary>View the initial workspace</summary>

![Guided workspace with six stored tests and an option to start a new migration](docs/screenshots/workspace.png)

</details>

## How it works

The React and TypeScript client has two views of the same run. FastAPI coordinates source mapping, validation, conversion and loading. PostgreSQL stores the source, expected values, destination rows and review history. A separate reader checks the destination without rerunning the transformation. Analysts can also compare an exported CSV against the saved expectation.

- [Architecture and design decisions](docs/architecture.md) explains transaction boundaries, record counts and what verification can prove.
- [API explorer](http://127.0.0.1:8080/docs) shows the endpoints when the app is running.
- [Automated checks](.github/workflows/ci.yml) cover backend tests against PostgreSQL, frontend tests, lint, a production build and a Docker Compose migration that survives app recreation.
- [Baseline checks](baseline/README.md) provide synthetic fixtures and repeatable scale measurements.

## Local operation and scope

Use fictional data only. The patient and facility profiles write to a simulated destination. This local demo has no live EHR connection or user authentication. Keep it on localhost.

Compose serves the app on port 8080. To change the port, set `APP_PORT` in a local `.env` using [.env.example](.env.example) as a template. Run `docker compose down` from the repository root to stop the services. The `caremigration-validator-data` volume retains runs across restarts.

## Development

AI tools assisted with implementation, code review, testing and documentation. The migration rules and comparisons use deterministic code. No AI service or API key is required to run the app.
