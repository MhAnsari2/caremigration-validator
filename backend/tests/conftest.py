import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# The tests directory is not an installed package. Keep the guard import local.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from db_guard import assert_safe_test_database, configure_test_environment

configure_test_environment()

from app.db import prepare_database
from app.main import app
from app.seed import reset_to_fixtures


@pytest.fixture(scope="session", autouse=True)
def _prepared_database():
    assert_safe_test_database()
    prepare_database()
    yield


@pytest.fixture(autouse=True)
def _fresh_fixtures():
    assert_safe_test_database()
    reset_to_fixtures()


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client
