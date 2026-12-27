# CareMigration Validator

Rehearse a CSV migration locally and check what actually reached PostgreSQL.
The app records rejected rows, shows the reasons and compares the loaded data
with a saved snapshot of the expected records.

Use **synthetic data only**. The destination simulates a healthcare system.
This project has no live clinical integration.

## Run a two-record migration

With Docker Compose v2 installed, run this command from the repository root.

```sh
docker compose up --build
```

1. Open [the local app](http://127.0.0.1:8080) and start a new migration.
2. Select the patient demographics profile and upload [successful-migration.csv](frontend/public/demonstrations/successful-migration.csv).
3. Review the mapping, migrate the records and run verification.

Expect **2 loaded and 2 matching**, with no missing, unexpected or changed records.
The [demo guide](docs/demonstrations.md) also covers readiness and transformation failures.

Run `docker compose down` to stop the app. The named volume
`caremigration-validator-data` retains the database. The optional
`.env.example` contains local placeholders. Keep any overrides in an untracked
`.env` file.

## Engineering

The React and TypeScript client calls a FastAPI backend. The backend runs
versioned SQL migrations on startup. Verification reads the destination
independently of the transformation code. See the [architecture](docs/architecture.md)
and [synthetic baseline checks](baseline/README.md).

The [CI workflow](.github/workflows/ci.yml) runs the Python tests against an
isolated PostgreSQL database and checks the frontend with tests, lint and a
production build. Never point the tests at a database with data you want to keep.

Development included AI assistance with implementation, review and testing.
