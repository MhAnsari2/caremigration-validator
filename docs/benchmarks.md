# Patient migration benchmarks

Use **Patient demographics v1** for both synthetic files. Start the app with
`docker compose up --build` and open [the local workspace](http://127.0.0.1:8080).
Download a sample, choose it in a new migration and select **Check data**,
**Convert and import**, then **Verify results**.

## Find the 20 excluded records

[1,000 mixed records](../frontend/public/demonstrations/patients-1000-mixed.csv)
contain four errors in each group of 200 records. The first group illustrates
each failure. Add 200, 400, 600 or 800 to the numeric part of the ID for the other groups.

| First example | Field and problem | Stage | Rule | Records |
| --- | --- | --- | --- | ---: |
| SYN-00001 | Missing family name | Readiness | RDY-REQ-01 | 5 |
| SYN-00002 | Impossible birth date, 1990-02-31 | Readiness | RDY-FMT-01 | 5 |
| SYN-00003 | Administrative sex code X has no mapping in this profile | Conversion | TRN-MAP-01 | 5 |
| SYN-00004 | Given name has 41 characters, maximum 40 | Conversion | OUT-LEN-01 | 5 |

After readiness, 990 records remain eligible. Conversion excludes another 10.
All 980 expected records load and match. Try opening SYN-00003 in the exception
explorer to inspect the original value and rule.

[10,000 valid records](../frontend/public/demonstrations/patients-10000-valid.csv)
exercise the configured row limit. The file includes padded names, empty middle
names and alternate code spellings. All 10,000 destination rows matched the
independently calculated values. A separate 10,001-row upload returned HTTP 422
in every trial.

## Measured results

Each cell shows seconds for one complete sequence of API requests. The median
is the middle of the three totals, displayed to the nearest millisecond.

| Input | Trial 1 | Trial 2 | Trial 3 | Median |
| --- | ---: | ---: | ---: | ---: |
| 100 valid | 0.187 | 0.168 | 0.229 | 0.187 |
| 1,000 valid | 1.042 | 0.873 | 0.945 | 0.945 |
| 1,000 mixed | 0.963 | 0.861 | 0.919 | 0.919 |
| 5,000 valid | 4.511 | 5.159 | 4.923 | 4.923 |
| 10,000 valid | 10.196 | 9.045 | 9.006 | 9.045 |

[Download the stage timings and counts](../baseline/benchmark-results.csv).
For example, trial 2 at 10,000 rows took 2.093 s to create the run and check
readiness, 6.215 s to migrate and 0.737 s to verify.

### Method and limits

Three sequential invocations on one Linux x86-64 workspace used Python 3.12.16,
FastAPI TestClient and local PostgreSQL 16.15. The test database started empty
and retained runs between trials. Each invocation used the order shown above.
The timer sums three in-process requests, rounded individually to milliseconds.
It excludes startup, CSV generation, browser rendering, network latency and the
additional independent SQL comparison. These results describe one client on
synthetic data. They do not estimate concurrent production throughput.

### Repeat the measurement

Use Python 3.12 in an activated virtual environment and a dedicated disposable
PostgreSQL 16 instance. Follow the [CI database setup](../.github/workflows/ci.yml)
for the three environment variables. Set `SUPERUSER_URL` for setup only and
use distinct roles and databases for `DATABASE_URL` and `TEST_DATABASE_URL`.
The setup script adjusts database privileges. Never use a shared or live instance.

From the repository root in a POSIX shell, run the following commands.

```sh
set -e
python -m pip install --require-hashes -r backend/requirements-dev.lock -r backend/requirements-build.lock
python -m pip install --no-deps --no-build-isolation ./backend
python backend/scripts/prepare_isolated_databases.py
for trial in 1 2 3; do
  python baseline/measure_scale.py
done
```

The [runner](../baseline/measure_scale.py) checks both published CSVs against
the [synthetic generator](../baseline/specify.py) and uploads the actual files.
It generates the other cases in memory. It checks status codes, counts,
verification and destination values, and exits with an error on a mismatch.
