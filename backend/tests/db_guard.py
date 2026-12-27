"""Checks that pytest cannot reset the application database.

The application reads DATABASE_URL. Tests require a separate TEST_DATABASE_URL
and switch the process to it only after these checks. Destructive work must
call assert_safe_test_database() first and use the database that connection
actually opened.
"""

import os
from urllib.parse import urlsplit

from app.db import database_name, get_pool, load_local_env

_test_database_url = ""
_application_database_url = ""


def configured_test_database_url() -> str:
    return _test_database_url


def application_database_url() -> str:
    return _application_database_url


def require_distinct_test_database(test_url: str, application_url: str) -> None:
    if not test_url.strip():
        raise RuntimeError(
            "TEST_DATABASE_URL is required. Pytest does not fall back to DATABASE_URL."
        )
    if not application_url.strip():
        raise RuntimeError(
            "DATABASE_URL is required so tests can confirm they are not connected "
            "to the application database."
        )
    test_name = database_name(test_url)
    application_name = database_name(application_url)
    if test_name == application_name:
        raise RuntimeError(
            f"TEST_DATABASE_URL names {test_name!r}, the same database as "
            "DATABASE_URL. Point tests at a separate database."
        )
    if not test_name.endswith("_test"):
        raise RuntimeError(
            f"Refusing test database {test_name!r}. Its name must end with _test."
        )
    test_user = urlsplit(test_url).username
    application_user = urlsplit(application_url).username
    if not test_user or not application_user or test_user == application_user:
        raise RuntimeError(
            "TEST_DATABASE_URL must use a dedicated database role, not the "
            "application role in DATABASE_URL."
        )


def configure_test_environment() -> None:
    """Require TEST_DATABASE_URL, then point DATABASE_URL at that database."""
    global _test_database_url, _application_database_url
    load_local_env()
    test_url = os.environ.get("TEST_DATABASE_URL", "").strip()
    application_url = os.environ.get("DATABASE_URL", "").strip()
    require_distinct_test_database(test_url, application_url)
    _test_database_url = test_url
    _application_database_url = application_url
    os.environ["DATABASE_URL"] = test_url


def assert_safe_test_database() -> None:
    """Confirm the open connection is the test database and cannot write the app one."""
    expected = database_name(_test_database_url)
    application_name = database_name(_application_database_url)
    with get_pool().connection() as conn:
        row = conn.execute(
            "SELECT current_database() AS database, current_user AS role"
        ).fetchone()
        actual = row["database"]
        if actual != expected:
            raise RuntimeError(
                f"Connected to database {actual!r}, but TEST_DATABASE_URL names "
                f"{expected!r}. Refusing to reset or migrate."
            )
        if actual == application_name:
            raise RuntimeError(
                f"Connected to the application database {actual!r}. "
                "Refusing destructive test operations."
            )
        for privilege in ("CONNECT", "CREATE", "TEMPORARY"):
            allowed = conn.execute(
                "SELECT has_database_privilege(current_user, %s, %s) AS allowed",
                (application_name, privilege),
            ).fetchone()["allowed"]
            if allowed:
                raise RuntimeError(
                    f"Test role {row['role']} has {privilege} on application "
                    f"database {application_name}. Destructive tests require a role "
                    "with no access to that database."
                )
