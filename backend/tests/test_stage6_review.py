import asyncio
import inspect
import threading
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import Connection
from psycopg.errors import LockNotAvailable

from app.db import (
    MIGRATION_ADVISORY_LOCK,
    acquire_migration_lock,
    apply_migrations,
    get_pool,
)
from app.fixtures import PATIENT_PROFILE
from samples import csv_upload
from app.repository import repository
import db_guard
from db_guard import (
    application_database_url,
    assert_safe_test_database,
    configured_test_database_url,
    database_name,
    require_distinct_test_database,
)




def test_test_database_url_is_required_and_must_be_a_different_role():
    application_url = "postgresql://care_migration@127.0.0.1/care_migration"
    with pytest.raises(RuntimeError, match="TEST_DATABASE_URL is required"):
        require_distinct_test_database("", application_url)
    with pytest.raises(RuntimeError, match="same database"):
        require_distinct_test_database(
            "postgresql://care_migration_test@127.0.0.1/care_migration",
            application_url,
        )
    with pytest.raises(RuntimeError, match="dedicated database role"):
        require_distinct_test_database(
            "postgresql://care_migration@127.0.0.1/care_migration_test",
            application_url,
        )


def test_guard_uses_the_connected_database_before_destructive_work(monkeypatch):
    monkeypatch.setattr(
        db_guard,
        "_test_database_url",
        application_database_url(),
    )
    with pytest.raises(RuntimeError, match="Connected to database"):
        assert_safe_test_database()


def test_suite_is_connected_to_the_dedicated_test_database():
    with get_pool().connection() as conn:
        row = conn.execute(
            "SELECT current_database() AS database, current_user AS role"
        ).fetchone()
    assert row["database"] == database_name(configured_test_database_url())
    assert row["role"] == urlsplit(configured_test_database_url()).username
    assert row["database"] != database_name(application_database_url())
    assert row["role"] != urlsplit(application_database_url()).username


def test_test_role_cannot_connect_to_the_application_database():
    parts = urlsplit(configured_test_database_url())
    application_name = database_name(application_database_url())
    attempted = urlunsplit(
        (parts.scheme, parts.netloc, f"/{application_name}", parts.query, "")
    )
    connection = None
    try:
        connection = psycopg.connect(attempted, connect_timeout=5)
    except psycopg.OperationalError as error:
        assert "permission denied" in str(error)
    else:
        connection.close()
        pytest.fail("the test role connected to the application database")
    finally:
        if connection is not None and not connection.closed:
            connection.close()


def test_migration_lock_is_acquired_before_schema_bootstrap():
    source = inspect.getsource(apply_migrations)
    assert source.index("acquire_migration_lock") < source.index("_execute_script")
    lock_source = inspect.getsource(acquire_migration_lock)
    assert "pg_advisory_xact_lock" in lock_source


def test_second_migration_waits_on_the_transaction_lock():
    with get_pool().connection() as holder:
        with holder.transaction():
            acquire_migration_lock(holder)
            with get_pool().connection() as waiter:
                waiter.execute("SET lock_timeout = '300ms'")
                with pytest.raises(LockNotAvailable):
                    with waiter.transaction():
                        apply_migrations(waiter)
            held = holder.execute(
                """
                SELECT count(*) AS n
                FROM pg_locks
                WHERE locktype = 'advisory'
                  AND classid = %s
                  AND objid = %s
                  AND objsubid = 2
                  AND granted
                  AND pid = pg_backend_pid()
                """,
                MIGRATION_ADVISORY_LOCK,
            ).fetchone()
            assert held["n"] == 1
        released = holder.execute(
            """
            SELECT count(*) AS n
            FROM pg_locks
            WHERE locktype = 'advisory'
              AND classid = %s
              AND objid = %s
              AND objsubid = 2
              AND pid = pg_backend_pid()
            """,
            MIGRATION_ADVISORY_LOCK,
        ).fetchone()
        assert released["n"] == 0


def test_list_and_detail_read_the_run_and_attempts_from_one_snapshot(monkeypatch):
    statements: list[str] = []
    levels: list[str] = []
    original = Connection.execute

    def execute(self, query, params=None, **kwargs):
        text = " ".join(str(query).split())
        if "application.runs" in text:
            statements.append(text)
            level = original(self, "SHOW transaction_isolation").fetchone()
            levels.append(level["transaction_isolation"])
        if params is None:
            return original(self, query, **kwargs)
        return original(self, query, params, **kwargs)

    monkeypatch.setattr(Connection, "execute", execute)
    listed = repository.list_runs()
    detail = repository.get_run("run-1043")
    assert detail is not None
    match = next(run for run in listed if run.id == "run-1043")
    assert match.verification_attempts == detail.verification_attempts
    assert len(statements) == 2
    assert all("verification_attempts" in sql for sql in statements)
    assert levels == ["repeatable read", "repeatable read"]


def test_create_run_database_work_leaves_the_event_loop(
    client: TestClient, monkeypatch
) -> None:
    from app import operations

    observed: dict[str, object] = {}
    real = operations.create_run

    def wrapped(
        name: str,
        profile_id: str,
        source_file_name: str,
        contents: bytes,
        column_mapping: str | None = None,
        configuration_revision_id: str | None = None,
        configuration_confirmed: bool = False,
    ):
        try:
            asyncio.get_running_loop()
            observed["on_loop"] = True
        except RuntimeError:
            observed["on_loop"] = False
        observed["thread"] = threading.get_ident()
        return real(
            name,
            profile_id,
            source_file_name,
            contents,
            column_mapping,
            configuration_revision_id,
            configuration_confirmed,
        )

    monkeypatch.setattr(operations, "create_run", wrapped)
    response = client.post(
        "/api/runs",
        data={"name": "Off loop", "profile_id": PATIENT_PROFILE.id},
        files=csv_upload(),
    )
    assert response.status_code == 201
    assert observed["on_loop"] is False
    assert observed["thread"] != threading.get_ident()
