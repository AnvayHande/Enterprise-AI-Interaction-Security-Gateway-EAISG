import os

# Must be set before importing application modules so settings pick them up.
os.environ["AUTO_CREATE_TABLES"] = "false"
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-with-more-than-32-characters")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.main import app
from database.models import AIDestination, Base, User
from database.session import get_db
from security.auth import get_password_hash

# Use a single in-memory SQLite connection shared across request threads.
SQLALCHEMY_DATABASE_URL = "sqlite://"

engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

TEST_PASSWORD = "TestPassword123!"


@pytest.fixture(autouse=True)
def reset_login_rate_limiter():
    from backend.routes.auth import _LOGIN_ATTEMPTS

    _LOGIN_ATTEMPTS.clear()
    yield


@pytest.fixture(scope="function")
def db_session():
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture(scope="function")
def client(db_session):
    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def make_user(db_session):
    def _make_user(username="testuser", role="EMPLOYEE", is_active=True):
        user = User(
            username=username,
            email=f"{username}@example.com",
            hashed_password=get_password_hash(TEST_PASSWORD),
            role=role,
            is_active=is_active,
        )
        db_session.add(user)
        db_session.commit()
        db_session.refresh(user)
        return user

    return _make_user


@pytest.fixture
def admin_user(make_user):
    return make_user(username="testadmin", role="ADMIN")


@pytest.fixture
def employee_user(make_user):
    return make_user(username="testemployee", role="EMPLOYEE")


@pytest.fixture
def auth_headers(client):
    def _headers(username="testadmin", password=TEST_PASSWORD):
        response = client.post(
            "/api/v1/auth/login",
            data={"username": username, "password": password},
        )
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    return _headers


@pytest.fixture
def admin_headers(admin_user, auth_headers):
    return auth_headers(username=admin_user.username)


@pytest.fixture
def employee_headers(employee_user, auth_headers):
    return auth_headers(username=employee_user.username)


@pytest.fixture
def destination(db_session):
    item = AIDestination(
        name="ChatGPT",
        provider="openai",
        trust_level="PUBLIC",
        is_active=True,
    )
    db_session.add(item)
    db_session.commit()
    db_session.refresh(item)
    return item
