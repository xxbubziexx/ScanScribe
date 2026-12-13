"""Tests verifying persistent JWT login sessions without expiration timeouts."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from jose import jwt
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401 - register all ORM models on Base.metadata
from app.config import get_settings
from app.database import Base, get_db
from app.main import app
from app.models.user import User
from app.routes.auth import create_access_token, get_password_hash


@pytest.fixture()
def auth_client():
    """Isolated SQLite DB + TestClient for auth session verification."""
    eng = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=eng)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    db = Session()
    try:
        alice = User(
            username="alice",
            email="alice@scanscribe.local",
            hashed_password=get_password_hash("StrongPass123!"),
            is_active=True,
            is_admin=True,
        )
        inactive = User(
            username="disabled_bob",
            email="bob@scanscribe.local",
            hashed_password=get_password_hash("StrongPass123!"),
            is_active=False,
            is_admin=False,
        )
        db.add_all([alice, inactive])
        db.commit()
    finally:
        db.close()

    def _override_db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)
    try:
        yield client
    finally:
        app.dependency_overrides.clear()
        eng.dispose()


def test_create_access_token_omits_exp_by_default():
    settings = get_settings()
    token = create_access_token({"sub": "alice"})
    payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
    assert payload["sub"] == "alice"
    assert "exp" not in payload


def test_login_issues_non_expiring_token_and_past_exp_tokens_stay_valid(auth_client):
    settings = get_settings()

    # 1) Login returns a token with no exp claim that authenticates /api/auth/me
    res_login = auth_client.post(
        "/api/auth/login",
        data={"username": "alice", "password": "StrongPass123!"},
    )
    assert res_login.status_code == 200
    token = res_login.json()["access_token"]
    decoded = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
    assert "exp" not in decoded

    res_me = auth_client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert res_me.status_code == 200
    assert res_me.json()["username"] == "alice"

    # 2) Legacy token with a past exp claim still validates cleanly (no timeout)
    past_token = create_access_token({"sub": "alice"}, expires_delta=timedelta(hours=-2))
    res_past = auth_client.get("/api/auth/me", headers={"Authorization": f"Bearer {past_token}"})
    assert res_past.status_code == 200
    assert res_past.json()["username"] == "alice"

    # 3) Wrong signature is still strictly rejected with 401
    forged_token = jwt.encode({"sub": "alice"}, "wrong-secret-key", algorithm=settings.algorithm)
    res_forged = auth_client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {forged_token}"},
    )
    assert res_forged.status_code == 401

    # 4) Inactive user is still rejected with 400
    inactive_token = create_access_token({"sub": "disabled_bob"})
    res_inactive = auth_client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {inactive_token}"},
    )
    assert res_inactive.status_code == 400
