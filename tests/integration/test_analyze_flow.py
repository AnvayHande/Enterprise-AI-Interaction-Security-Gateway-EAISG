from unittest.mock import patch

import pytest

from database.models import AIDestination, Policy, Request


def _mock_findings(findings):
    return patch("backend.routes.analyze._run_detectors", return_value=findings)


def _mock_ml():
    return patch("backend.routes.analyze.ml_classifier.analyze", return_value=[])


def test_analyze_requires_authentication(client):
    response = client.post(
        "/api/v1/analyze/prompt",
        json={"destination_id": 1, "prompt": "Hello world!"},
    )
    assert response.status_code == 401


def test_analyze_prompt_allow(client, admin_headers, destination):
    payload = {"destination_id": destination.id, "prompt": "Hello world!"}

    with _mock_ml(), patch(
        "ai_engine.agents.graph.GraphOrchestrator.analyze", return_value=[]
    ):
        response = client.post(
            "/api/v1/analyze/prompt", json=payload, headers=admin_headers
        )

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["final_action"] == "ALLOW"
    assert "risk_score" in data
    assert data["provider_response"]


def test_analyze_prompt_block(client, admin_headers, destination):
    payload = {
        "destination_id": destination.id,
        "prompt": "Here is my key: AKIA1234567890ABCDEF",
    }

    with _mock_ml(), patch(
        "ai_engine.agents.graph.GraphOrchestrator.analyze", return_value=[]
    ):
        response = client.post(
            "/api/v1/analyze/prompt", json=payload, headers=admin_headers
        )

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["final_action"] == "BLOCK"
    assert data["risk_score"] > 0.8
    assert data["provider_response"] is None


def test_warn_policy_allows_with_warning(client, db_session, admin_headers, destination):
    db_session.add(
        Policy(
            name="Warn on PII",
            priority=50,
            enabled=True,
            action="WARN",
            conditions={"category": "PII", "min_confidence": 0.5},
        )
    )
    db_session.commit()

    findings = [
        {
            "category": "PII",
            "confidence": 0.6,
            "detector_source": "TEST",
            "evidence": "redacted",
        }
    ]

    with _mock_findings(findings):
        response = client.post(
            "/api/v1/analyze/prompt",
            json={"destination_id": destination.id, "prompt": "Jane Doe, 123 Main St"},
            headers=admin_headers,
        )

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["final_action"] == "WARN"
    # WARN must still be routed to the provider.
    assert data["provider_response"]


def test_sanitize_policy_redacts_and_routes(client, db_session, admin_headers, destination):
    db_session.add(
        Policy(
            name="Sanitize PII",
            priority=50,
            enabled=True,
            action="SANITIZE",
            conditions={"category": "PII", "min_confidence": 0.5},
        )
    )
    db_session.commit()

    text = "My email is jane@example.com"
    start = text.index("jane@example.com")
    findings = [
        {
            "category": "PII",
            "confidence": 0.6,
            "detector_source": "TEST",
            "evidence": "jane...",
            "start_idx": start,
            "end_idx": start + len("jane@example.com"),
        }
    ]
    sanitized_text = "My email is <PII_REDACTED>"

    def _mock_run_detectors(input_text):
        if input_text == text:
            return findings
        # For sanitized content, return no findings (redaction worked)
        return []

    with patch("backend.routes.analyze._run_detectors", side_effect=_mock_run_detectors), \
         patch("ai_engine.agents.graph.GraphOrchestrator.analyze", return_value=[]):
        response = client.post(
            "/api/v1/analyze/prompt",
            json={"destination_id": destination.id, "prompt": text},
            headers=admin_headers,
        )

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["final_action"] == "SANITIZE"
    assert data["sanitized_content"] == sanitized_text
    assert data["provider_response"]


def test_review_policy_creates_pending_request(client, db_session, admin_headers, destination):
    db_session.add(
        Policy(
            name="Review secrets",
            priority=50,
            enabled=True,
            action="REVIEW",
            conditions={"category": "CREDENTIALS", "min_confidence": 0.5},
        )
    )
    db_session.commit()

    # Use lower confidence so default action is not BLOCK (deny-overrides)
    # With confidence 0.6, risk_score will be below high threshold
    findings = [
        {
            "category": "CREDENTIALS",
            "confidence": 0.6,
            "detector_source": "TEST",
            "evidence": "redacted",
        }
    ]

    with _mock_findings(findings):
        response = client.post(
            "/api/v1/analyze/prompt",
            json={"destination_id": destination.id, "prompt": "my credentials"},
            headers=admin_headers,
        )

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["final_action"] == "APPROVAL_PENDING"
    assert data["provider_response"] == "[PENDING MANUAL REVIEW]"

    stored = db_session.get(Request, data["request_id"])
    assert stored is not None
    assert stored.status == "PENDING"


def test_destination_never_created_from_client_model_name(
    client, db_session, admin_headers, destination
):
    before = db_session.query(AIDestination).count()

    with _mock_ml(), patch(
        "ai_engine.agents.graph.GraphOrchestrator.analyze", return_value=[]
    ):
        response = client.post(
            "/api/v1/analyze/prompt",
            json={
                "destination_id": destination.id,
                "ai_model": "Totally Made Up AI",
                "prompt": "Hello",
            },
            headers=admin_headers,
        )

    # Invalid AI model name should be rejected with 400, not create a new destination
    assert response.status_code == 400
    assert db_session.query(AIDestination).count() == before


def test_destination_name_resolves_to_seeded_platform(
    client, db_session, admin_headers, destination
):
    other = AIDestination(name="Claude", provider="anthropic", is_active=True)
    db_session.add(other)
    db_session.commit()

    with _mock_ml(), patch(
        "ai_engine.agents.graph.GraphOrchestrator.analyze", return_value=[]
    ):
        response = client.post(
            "/api/v1/analyze/prompt",
            json={
                "destination_id": destination.id,
                "ai_model": "Claude",
                "prompt": "Hello",
            },
            headers=admin_headers,
        )

    assert response.status_code == 200, response.text
    assert response.json()["provider_used"] == other.id


def test_deduplication_disabled_by_default(client, admin_headers, destination):
    with _mock_ml(), patch(
        "ai_engine.agents.graph.GraphOrchestrator.analyze", return_value=[]
    ):
        first = client.post(
            "/api/v1/analyze/prompt",
            json={"destination_id": destination.id, "prompt": "same text"},
            headers=admin_headers,
        )
        second = client.post(
            "/api/v1/analyze/prompt",
            json={"destination_id": destination.id, "prompt": "same text"},
            headers=admin_headers,
        )

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["request_id"] != second.json()["request_id"]


def test_employee_cannot_manage_policies(client, employee_headers):
    response = client.post(
        "/api/v1/policies/",
        json={"name": "Nope", "action": "BLOCK", "conditions": {}},
        headers=employee_headers,
    )
    assert response.status_code == 403


def test_employee_cannot_list_users(client, employee_headers):
    response = client.get("/api/v1/settings/users", headers=employee_headers)
    assert response.status_code == 403


def test_employee_dashboard_only_sees_own_requests(
    client, db_session, admin_user, employee_user, admin_headers, destination
):
    db_session.add_all(
        [
            Request(
                user_id=admin_user.id,
                destination_id=destination.id,
                request_hash="a",
                raw_content_hash="a",
                status="PROCESSED",
                final_action="ALLOW",
                risk_score=0.1,
            ),
            Request(
                user_id=employee_user.id,
                destination_id=destination.id,
                request_hash="b",
                raw_content_hash="b",
                status="PROCESSED",
                final_action="ALLOW",
                risk_score=0.2,
            ),
        ]
    )
    db_session.commit()

    login = client.post(
        "/api/v1/auth/login",
        data={"username": employee_user.username, "password": "TestPassword123!"},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    response = client.get("/api/v1/dashboard/requests", headers=headers)
    assert response.status_code == 200
    rows = response.json()
    assert len(rows) == 1
    assert rows[0]["user_id"] == employee_user.id


def test_admin_can_update_risk_weights(client, admin_headers):
    response = client.put(
        "/api/v1/settings/risk-weights",
        json={
            "boost_amount": 0.2,
            "max_score": 1.0,
            "low_risk_threshold": 0.3,
            "high_risk_threshold": 0.7,
        },
        headers=admin_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["high_risk_threshold"] == 0.7

    invalid = client.put(
        "/api/v1/settings/risk-weights",
        json={"low_risk_threshold": 0.9, "high_risk_threshold": 0.5},
        headers=admin_headers,
    )
    assert invalid.status_code == 400
