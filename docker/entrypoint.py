"""Start the packaged application after PostgreSQL accepts a connection.

Compose passes the database user, password, host, and name. This process
builds DATABASE_URL from those parts when the variable is not already set,
waits until a connection succeeds, then replaces itself with uvicorn.
Migrations and the one-time fixture insert run in the application lifespan.
This script does not migrate, seed, truncate, or delete rows.
"""

import os
import sys
import time
from urllib.parse import quote, unquote, urlsplit


def _report(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def database_url_from_parts() -> str:
    required = {
        "POSTGRES_USER": os.environ.get("POSTGRES_USER", "").strip(),
        "POSTGRES_PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
        "POSTGRES_HOST": os.environ.get("POSTGRES_HOST", "").strip(),
        "POSTGRES_DB": os.environ.get("POSTGRES_DB", "").strip(),
    }
    missing = [name for name, value in required.items() if value == ""]
    if missing:
        _report(
            "The application did not start. DATABASE_URL is unset, so "
            + ", ".join(missing)
            + " must name the compose PostgreSQL service. Copy .env.example "
            "to .env or set those variables. No database connection was attempted."
        )
        raise SystemExit(1)
    port = os.environ.get("POSTGRES_PORT", "5432").strip() or "5432"
    user = quote(required["POSTGRES_USER"], safe="")
    password = quote(required["POSTGRES_PASSWORD"], safe="")
    database = quote(required["POSTGRES_DB"], safe="")
    return (
        f"postgresql://{user}:{password}@{required['POSTGRES_HOST']}:"
        f"{port}/{database}"
    )


def ensure_database_url() -> str:
    configured = os.environ.get("DATABASE_URL", "").strip()
    if configured:
        return configured
    url = database_url_from_parts()
    os.environ["DATABASE_URL"] = url
    return url


def wait_seconds() -> float:
    raw = os.environ.get("DATABASE_WAIT_SECONDS", "60").strip() or "60"
    try:
        value = float(raw)
    except ValueError:
        _report(
            f"DATABASE_WAIT_SECONDS must be a number of seconds, not {raw!r}. "
            "The application did not start."
        )
        raise SystemExit(1)
    if value < 0:
        _report(
            "DATABASE_WAIT_SECONDS must be zero or greater. "
            "The application did not start."
        )
        raise SystemExit(1)
    return value


def wait_for_database(url: str) -> None:
    import psycopg

    from app.db import redact_database_url

    redacted = redact_database_url(url)
    deadline = time.monotonic() + wait_seconds()
    attempt = 0
    last = "the connection was not attempted"
    while True:
        attempt += 1
        try:
            with psycopg.connect(url, connect_timeout=3) as conn:
                conn.execute("SELECT 1")
        except Exception as exc:
            last = _safe_error(exc, url)
            _report(
                f"Waiting for PostgreSQL at {redacted} (attempt {attempt}): {last}"
            )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                _report(
                    "PostgreSQL did not become ready. The application was not "
                    "started. Migrations did not run and no rows were changed. "
                    f"Last error: {last}. Check that the postgres service is "
                    "healthy, that the password matches .env, and that the "
                    "database name is the compose database."
                )
                raise SystemExit(1)
            time.sleep(min(2.0, remaining))
            continue
        _report(
            f"PostgreSQL is ready at {redacted}. Existing rows will be left in place."
        )
        return


def _safe_error(exc: BaseException, url: str) -> str:
    message = str(exc).splitlines()[0] if str(exc) else exc.__class__.__name__
    parts = urlsplit(url)
    if parts.password:
        message = message.replace(parts.password, "***")
        message = message.replace(unquote(parts.password), "***")
    return message


def main() -> None:
    url = ensure_database_url()
    wait_for_database(url)
    port = os.environ.get("APP_LISTEN_PORT", "8080").strip() or "8080"
    _report(f"Starting the application on port {port}.")
    os.execvp(
        "uvicorn",
        ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", port],
    )


if __name__ == "__main__":
    main()
