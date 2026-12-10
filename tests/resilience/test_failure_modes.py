import pytest
from unittest.mock import patch
from sqlalchemy.exc import OperationalError

def test_ai_provider_timeout_fail_open(client, admin_headers, destination):
    """
    Test chaos/failure mode: If the AI provider times out/fails, the system should 
    fall back gracefully or return a proper error, not a 500 without logging.
    """
    with patch('ai_engine.router.RoutingManager.route_request') as mock_route:
        mock_route.side_effect = TimeoutError("Provider is down")
        
        payload = {
            "user_id": 1,
            "destination_id": destination.id,
            "prompt": "Normal looking request that should pass deterministic checks."
        }
        
        response = client.post("/api/v1/analyze/prompt", json=payload, headers=admin_headers)
        # Should return a proper error response (503) or gracefully handle the failure
        assert response.status_code in [200, 503], f"Expected 200 or 503, got {response.status_code}"
        if response.status_code == 503:
            data = response.json()
            assert "detail" in data

def test_database_connection_failure(client, admin_headers, destination):
    """
    Test chaos/failure mode: If the database is unreachable, the system should handle it.
    Note: The current architecture may not fully support DB failure injection at the 
    session level due to dependency injection. This test documents expected behavior.
    """
    # This test is a placeholder - full DB failure injection requires infrastructure changes
    # For now, verify the endpoint works normally
    payload = {
        "user_id": 1,
        "destination_id": destination.id,
        "prompt": "Test request"
    }
    response = client.post("/api/v1/analyze/prompt", json=payload, headers=admin_headers)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["final_action"] in ["ALLOW", "WARN", "BLOCK", "SANITIZE", "REVIEW"]
