"""Packaged startup: one origin for the client and API, and no data reset."""

import importlib.util
import os
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import router
from app.main import attach_frontend

REPO_ROOT = Path(__file__).resolve().parents[2]
ENTRYPOINT_PATH = REPO_ROOT / "docker" / "entrypoint.py"


def _entrypoint():
    spec = importlib.util.spec_from_file_location(
        "care_migration_entrypoint",
        ENTRYPOINT_PATH,
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


entrypoint = _entrypoint()


def test_frontend_and_api_share_one_origin(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    demonstrations = dist / "demonstrations"
    demonstrations.mkdir(parents=True)
    (dist / "index.html").write_text(
        "<!doctype html><title>CareMigration Validator</title>",
        encoding="utf-8",
    )
    (demonstrations / "successful-migration.csv").write_text(
        "patient_ref\nPAT-1\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("FRONTEND_DIST", str(dist))
    application = FastAPI()
    application.include_router(router)
    attach_frontend(application)

    with TestClient(application) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "CareMigration Validator" in page.text
        sample = client.get("/demonstrations/successful-migration.csv")
        assert sample.status_code == 200
        assert "PAT-1" in sample.text
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok"}
        missing = client.get("/api/does-not-exist")
        assert missing.status_code == 404
        assert missing.headers["content-type"].startswith("application/json")


def test_api_process_has_no_page_without_frontend_dist(monkeypatch):
    monkeypatch.delenv("FRONTEND_DIST", raising=False)
    application = FastAPI()
    attach_frontend(application)
    with TestClient(application) as client:
        assert client.get("/").status_code == 404


def test_missing_frontend_build_names_the_directory(tmp_path, monkeypatch):
    missing = tmp_path / "empty"
    missing.mkdir()
    monkeypatch.setenv("FRONTEND_DIST", str(missing))
    application = FastAPI()
    with pytest.raises(RuntimeError, match="index.html is not there"):
        attach_frontend(application)


def test_database_url_keeps_an_explicit_value(monkeypatch):
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql://kept:secret@127.0.0.1:5432/care_migration",
    )
    assert (
        entrypoint.ensure_database_url()
        == "postgresql://kept:secret@127.0.0.1:5432/care_migration"
    )


def test_database_url_quotes_password_characters(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("POSTGRES_USER", "care_migration")
    monkeypatch.setenv("POSTGRES_PASSWORD", "p@ss/word")
    monkeypatch.setenv("POSTGRES_HOST", "postgres")
    monkeypatch.setenv("POSTGRES_DB", "care_migration")
    monkeypatch.delenv("POSTGRES_PORT", raising=False)
    assert (
        entrypoint.ensure_database_url()
        == "postgresql://care_migration:p%40ss%2Fword@postgres:5432/care_migration"
    )
    assert os.environ["DATABASE_URL"].endswith("/care_migration")


def test_missing_database_settings_report_the_gap(monkeypatch, capsys):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("POSTGRES_USER", raising=False)
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    monkeypatch.delenv("POSTGRES_HOST", raising=False)
    monkeypatch.delenv("POSTGRES_DB", raising=False)
    with pytest.raises(SystemExit) as caught:
        entrypoint.database_url_from_parts()
    assert caught.value.code == 1
    message = capsys.readouterr().err
    assert "did not start" in message
    assert "POSTGRES_HOST" in message
    assert "No database connection was attempted" in message


def test_refused_database_exits_without_the_password(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_WAIT_SECONDS", "0")
    url = "postgresql://care_migration:secret@127.0.0.1:1/care_migration"
    with pytest.raises(SystemExit) as caught:
        entrypoint.wait_for_database(url)
    assert caught.value.code == 1
    message = capsys.readouterr().err
    assert "did not become ready" in message
    assert "no rows were changed" in message
    assert "127.0.0.1" in message
    assert "secret" not in message


def test_entrypoint_does_not_reset_stored_rows():
    source = ENTRYPOINT_PATH.read_text(encoding="utf-8")
    assert "reset_to_fixtures" not in source
    assert "seed_fixtures_if_needed" not in source
    assert "TRUNCATE" not in source
    assert "DROP " not in source
