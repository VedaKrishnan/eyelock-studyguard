from collections.abc import Generator
import os
from unittest.mock import patch

os.environ["ENABLE_BACKGROUND_SCHEDULER"] = "false"
os.environ["JWT_SECRET_KEY"] = "test-secret-key-at-least-32-characters-long"
os.environ["DATABASE_URL"] = "sqlite://"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.database import Base, get_db
from app.main import create_app


def register_verified_student(client, payload: dict[str, str]) -> dict[str, object]:
    """Provision a test student through the Firebase-backed registration flow."""
    email = payload["email"].strip().lower()
    id_token = f"test-firebase-id-token-{email}"
    claims: dict[str, object] = {
        "uid": f"test-firebase-uid-{email}",
        "email": email,
        "email_verified": False,
    }
    registration_payload = {**payload, "id_token": id_token}
    with patch("app.api.v1.auth.verify_firebase_id_token", return_value=claims):
        registration = client.post(
            "/api/v1/auth/student/register/firebase",
            json=registration_payload,
        )
        assert registration.status_code == 201, registration.text
        claims["email_verified"] = True
        verification = client.post(
            "/api/v1/auth/firebase/verify",
            json={"id_token": id_token},
        )
    assert verification.status_code == 200, verification.text
    data = verification.json()
    return {
        "access_token": data["access_token"],
        "user": data["linked_user"],
    }


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    assert engine.dialect.name == "sqlite", "Tests must run against isolated SQLite only"
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    get_settings.cache_clear()
    app = create_app()

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
