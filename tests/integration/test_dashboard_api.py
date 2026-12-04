import pytest


def test_dashboard_overview(client, admin_headers):
    response = client.get("/api/v1/dashboard/overview", headers=admin_headers)
    assert response.status_code == 200, response.text
    data = response.json()
    assert "total_requests" in data
    assert "decisions" in data
    assert "average_risk" in data


def test_dashboard_requests(client, admin_headers):
    response = client.get("/api/v1/dashboard/requests", headers=admin_headers)
    assert response.status_code == 200, response.text
    assert isinstance(response.json(), list)


def test_dashboard_findings(client, admin_headers):
    response = client.get("/api/v1/dashboard/findings", headers=admin_headers)
    assert response.status_code == 200, response.text
    assert isinstance(response.json(), list)


def test_dashboard_users_admin(client, admin_headers):
    response = client.get("/api/v1/dashboard/users", headers=admin_headers)
    assert response.status_code == 200, response.text
    assert isinstance(response.json(), list)


def test_dashboard_users_employee_forbidden(client, employee_headers):
    response = client.get("/api/v1/dashboard/users", headers=employee_headers)
    assert response.status_code == 403


def test_dashboard_requires_authentication(client):
    response = client.get("/api/v1/dashboard/overview")
    assert response.status_code == 401
