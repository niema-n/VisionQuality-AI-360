"""Isolated PostgreSQL fixtures for MS07 integration tests."""

import os
import secrets

import pytest
from alembic import command
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import text

from ms07_authentication.api.app import create_app
from ms07_authentication.configuration.settings import Settings
from ms07_authentication.infrastructure.database import Database, migration_config


@pytest.fixture(scope="session")
def pg_database():
    if os.environ.get("MS07_TEST_POSTGRES") != "1":
        if os.environ.get("MS07_REQUIRE_POSTGRES") == "1":  # CI: the PostgreSQL tests are mandatory, never skipped
            pytest.fail("MS07_REQUIRE_POSTGRES=1 but MS07_TEST_POSTGRES=1 is not set: the PostgreSQL tests cannot run")
        pytest.skip("MS07_TEST_POSTGRES=1 and an isolated ms07_test database are required")
    settings = Settings()
    if settings.db_name != "ms07_test":
        pytest.fail("PostgreSQL fixtures require the database name ms07_test")
    command.upgrade(migration_config(), "head")
    database = Database(settings.database_url())
    try:
        yield database
    finally:
        database.engine.dispose()


@pytest.fixture(scope="session")
def temp_signing_key(tmp_path_factory):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    path = tmp_path_factory.mktemp("service-signing") / "key.pem"
    path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
    ))
    return path


@pytest.fixture
def settings(pg_database, temp_signing_key):
    with pg_database.engine.begin() as conn:
        conn.execute(text("TRUNCATE accounts, api_keys, login_sessions, refresh_credentials, "
                          "login_buckets, audit_events RESTART IDENTITY"))
    return Settings(signing_key_file=temp_signing_key, login_account_limit=3, login_peer_limit=8)


@pytest.fixture
def api(settings):
    with TestClient(create_app(settings)) as client:
        yield client


@pytest.fixture
def admin(api):
    password = secrets.token_urlsafe(32)
    account = api.app.state.authentication.bootstrap_admin("root-admin", password)
    response = api.post("/v1/auth/login", json={"username": account.username, "password": password})
    assert response.status_code == 200
    return account, {"Authorization": f"Bearer {response.json()['access_token']}"}
