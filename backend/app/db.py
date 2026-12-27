"""PostgreSQL configuration, connection pool, and versioned migrations."""

import os
import sys
import threading
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"

# Two-key transaction lock. Distinct from the single-key id allocation lock.
MIGRATION_ADVISORY_LOCK = (6406, 1)

_pool: ConnectionPool | None = None
_pool_lock = threading.Lock()
_env_loaded = False

_BOOTSTRAP = """
CREATE SCHEMA IF NOT EXISTS application;

CREATE TABLE IF NOT EXISTS application.schema_migrations (
    version text PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
)
"""


def load_local_env() -> None:
    """Load the first .env found, without overriding variables already set."""
    global _env_loaded
    if _env_loaded:
        return
    _env_loaded = True
    backend_dir = Path(__file__).resolve().parents[1]
    for path in (backend_dir / ".env", backend_dir.parent / ".env"):
        if path.is_file():
            _apply_env_file(path)
            return


def database_url() -> str:
    load_local_env()
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError(
            "DATABASE_URL is required. Copy backend/.env.example to backend/.env "
            "and point it at a local PostgreSQL database. See README.md."
        )
    return url


def database_name(url: str | None = None) -> str:
    selected = url or database_url()
    name = urlsplit(selected).path.lstrip("/").split("/", 1)[0]
    if not name:
        raise RuntimeError(
            f"DATABASE_URL {redact_database_url(selected)} does not name a database."
        )
    return name


def redact_database_url(url: str) -> str:
    parts = urlsplit(url)
    if not parts.password:
        return url
    hostname = parts.hostname or ""
    username = parts.username or ""
    host = f"{username}:***@{hostname}" if username else f"***@{hostname}"
    if parts.port:
        host = f"{host}:{parts.port}"
    return urlunsplit((parts.scheme, host, parts.path, parts.query, parts.fragment))


def get_pool() -> ConnectionPool:
    global _pool
    with _pool_lock:
        if _pool is not None:
            return _pool
        url = database_url()
        pool: ConnectionPool | None = None
        try:
            pool = ConnectionPool(
                conninfo=url,
                min_size=1,
                max_size=5,
                open=True,
                kwargs={
                    "connect_timeout": 5,
                    "row_factory": dict_row,
                    "options": "-c timezone=UTC",
                },
            )
            with pool.connection() as conn:
                conn.execute("SELECT 1")
        except Exception as exc:
            if pool is not None:
                pool.close()
            raise RuntimeError(
                "Could not connect to PostgreSQL at "
                f"{redact_database_url(url)}. Check that the server is running "
                "and that DATABASE_URL matches the local role and database."
            ) from exc
        _pool = pool
        return _pool


def acquire_migration_lock(conn) -> None:
    """Take the migration lock for the current transaction, before any DDL."""
    conn.execute(
        "SELECT pg_advisory_xact_lock(%s, %s)",
        MIGRATION_ADVISORY_LOCK,
    )


def apply_migrations(conn) -> list[str]:
    """Apply unapplied SQL files in name order. Returns versions applied now.

    The caller must already be inside a transaction. The advisory lock is
    acquired before schema bootstrap and releases when that transaction ends.
    """
    acquire_migration_lock(conn)
    _execute_script(conn, _BOOTSTRAP)
    applied = {
        row["version"]
        for row in conn.execute(
            "SELECT version FROM application.schema_migrations"
        ).fetchall()
    }
    applied_now: list[str] = []
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        version = path.name
        if version in applied:
            continue
        try:
            _execute_script(conn, path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise RuntimeError(
                f"Migration {version} failed and was rolled back. "
                "Stored rows were left as they were. "
                f"{exc.__class__.__name__}: {exc}"
            ) from exc
        conn.execute(
            "INSERT INTO application.schema_migrations (version) VALUES (%s)",
            (version,),
        )
        applied_now.append(version)
    return applied_now


def prepare_database() -> None:
    """Open the pool, apply migrations, and seed synthetic fixtures once.

    A later call skips migrations that are already recorded and does not
    insert the canned fixtures again. It does not delete or rewrite stored rows.
    """
    redacted = redact_database_url(database_url())
    _startup(f"Preparing database {redacted}.")
    try:
        pool = get_pool()
        with pool.connection() as conn:
            with conn.transaction():
                applied = apply_migrations(conn)
    except Exception as exc:
        _startup(
            "Database preparation failed. No partial migration was kept. "
            f"{exc}"
        )
        raise
    if applied:
        _startup("Applied migrations: " + ", ".join(applied) + ".")
    else:
        _startup("Schema is current. No migrations were applied.")
    from app.seed import seed_fixtures_if_needed

    try:
        seeded = seed_fixtures_if_needed()
    except Exception as exc:
        _startup(
            "Fixture initialization failed before it could commit. "
            "A later startup can try the one-time insert again. "
            f"{exc}"
        )
        raise
    if seeded:
        _startup(
            "Inserted the historical canned fixtures. Later startups leave "
            "stored runs and issues in place."
        )
    else:
        _startup(
            "Seed marker is present. Stored runs and issues were left unchanged."
        )


def _startup(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _apply_env_file(path: Path) -> None:
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key:
            os.environ.setdefault(key, _strip_quotes(value.strip()))


def _strip_quotes(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        return value[1:-1]
    return value


def _execute_script(conn, script: str) -> None:
    for statement in _split_sql(script):
        conn.execute(statement)


def _split_sql(script: str) -> list[str]:
    """Split a migration script on semicolons.

    Line comments are removed first. Migration files must not contain semicolons
    inside string literals or function bodies.
    """
    lines: list[str] = []
    for line in script.splitlines():
        if line.strip().startswith("--"):
            continue
        lines.append(line)
    statements: list[str] = []
    for part in "\n".join(lines).split(";"):
        statement = part.strip()
        if statement:
            statements.append(statement)
    return statements
