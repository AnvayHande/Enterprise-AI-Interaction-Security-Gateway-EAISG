from database.models import Session as DBSession
from security.auth import hash_refresh_token


def test_login_and_me(client, admin_user):
    response = client.post(
        "/api/v1/auth/login",
        data={"username": admin_user.username, "password": "TestPassword123!"},
    )
    assert response.status_code == 200, response.text
    tokens = response.json()
    assert tokens["access_token"]
    assert tokens["refresh_token"]

    me = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert me.status_code == 200
    assert me.json()["username"] == admin_user.username
    assert me.json()["role"] == "ADMIN"


def test_login_rejects_bad_password(client, admin_user):
    response = client.post(
        "/api/v1/auth/login",
        data={"username": admin_user.username, "password": "wrong-password"},
    )
    assert response.status_code == 401


def test_login_rejects_inactive_user(client, make_user):
    user = make_user(username="inactive", role="EMPLOYEE", is_active=False)
    response = client.post(
        "/api/v1/auth/login",
        data={"username": user.username, "password": "TestPassword123!"},
    )
    assert response.status_code == 403


def test_me_rejects_missing_token(client):
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401


def test_refresh_token_issue_and_revocation(client, admin_user, db_session):
    login = client.post(
        "/api/v1/auth/login",
        data={"username": admin_user.username, "password": "TestPassword123!"},
    )
    tokens = login.json()

    refreshed = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["access_token"]

    # An access token must not be usable as a refresh token.
    wrong_type = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens["access_token"]},
    )
    assert wrong_type.status_code == 401

    stored = (
        db_session.query(DBSession)
        .filter(DBSession.refresh_token == hash_refresh_token(tokens["refresh_token"]))
        .first()
    )
    assert stored is not None
    # Sessions expire after the configured number of days, not 1900-01-01.
    assert stored.expires_at.year >= 2026

    logout = client.post(
        "/api/v1/auth/logout", params={"refresh_token": tokens["refresh_token"]}
    )
    assert logout.status_code == 200

    revoked = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )
    assert revoked.status_code == 401


def test_employee_cannot_access_admin_settings(client, employee_headers):
    assert (
        client.get("/api/v1/settings/users", headers=employee_headers).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/settings/destinations",
            json={"name": "x", "provider": "openai"},
            headers=employee_headers,
        ).status_code
        == 403
    )
