"""Create the application database and a separate test database.

The test role can connect only to the test database. This script does not
drop a database and does not delete rows. An existing database is left in
place; privileges are applied again.

Environment:
  SUPERUSER_URL      superuser connection, used only for this setup
  DATABASE_URL       application role, password, and database
  TEST_DATABASE_URL  test role, password, and database

Passwords are never printed.
"""

import os
import sys
from urllib.parse import unquote, urlsplit

import psycopg
from psycopg import sql


def _parts(url: str, label: str) -> tuple[str, str, str]:
    parsed = urlsplit(url)
    user = unquote(parsed.username or "")
    password = unquote(parsed.password or "")
    database = unquote(parsed.path.lstrip("/").split("/", 1)[0])
    if not user or not password or not database:
        raise SystemExit(
            f"{label} must include a user, a password, and a database name. "
            "The databases were not changed."
        )
    if not user.replace("_", "").isalnum() or not database.replace("_", "").isalnum():
        raise SystemExit(
            f"{label} uses a user or database name this script does not quote. "
            "Use letters, digits, and underscores. The databases were not changed."
        )
    return user, password, database


def _ensure_role(conn, name: str, password: str) -> str:
    existing = conn.execute(
        "SELECT 1 FROM pg_roles WHERE rolname = %s",
        (name,),
    ).fetchone()
    statement = "ALTER ROLE" if existing else "CREATE ROLE"
    conn.execute(
        sql.SQL("{} {} LOGIN PASSWORD {}").format(
            sql.SQL(statement),
            sql.Identifier(name),
            sql.Literal(password),
        )
    )
    return "updated" if existing else "created"


def _ensure_database(conn, name: str, owner: str) -> str:
    existing = conn.execute(
        "SELECT 1 FROM pg_database WHERE datname = %s",
        (name,),
    ).fetchone()
    if existing:
        return "left in place"
    conn.execute(
        sql.SQL("CREATE DATABASE {} OWNER {}").format(
            sql.Identifier(name),
            sql.Identifier(owner),
        )
    )
    return "created"


def _restrict(conn, database: str, owner: str) -> None:
    conn.execute(
        sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(database))
    )
    conn.execute(
        sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO {}").format(
            sql.Identifier(database),
            sql.Identifier(owner),
        )
    )


def main() -> None:
    superuser_url = os.environ.get("SUPERUSER_URL", "").strip()
    application_url = os.environ.get("DATABASE_URL", "").strip()
    test_url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not superuser_url or not application_url or not test_url:
        raise SystemExit(
            "SUPERUSER_URL, DATABASE_URL, and TEST_DATABASE_URL are required. "
            "The databases were not changed."
        )
    app_user, app_password, app_database = _parts(application_url, "DATABASE_URL")
    test_user, test_password, test_database = _parts(test_url, "TEST_DATABASE_URL")
    if app_database == test_database or app_user == test_user:
        raise SystemExit(
            "The test database and role must differ from the application "
            "database and role. The databases were not changed."
        )
    if not test_database.endswith("_test"):
        raise SystemExit(
            f"Refusing test database {test_database!r}. Its name must end with _test. "
            "The databases were not changed."
        )
    with psycopg.connect(superuser_url, autocommit=True) as conn:
        app_role = _ensure_role(conn, app_user, app_password)
        test_role = _ensure_role(conn, test_user, test_password)
        app_state = _ensure_database(conn, app_database, app_user)
        test_state = _ensure_database(conn, test_database, test_user)
        _restrict(conn, app_database, app_user)
        _restrict(conn, test_database, test_user)
    print(
        f"Application role {app_user} {app_role}. "
        f"Database {app_database} {app_state}.",
        file=sys.stderr,
    )
    print(
        f"Test role {test_user} {test_role}. "
        f"Database {test_database} {test_state}.",
        file=sys.stderr,
    )
    print("No database was dropped and no rows were deleted.", file=sys.stderr)


if __name__ == "__main__":
    main()
