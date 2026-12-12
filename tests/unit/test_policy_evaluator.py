import pytest
from unittest.mock import MagicMock

from database.models import Policy, User
from policy_engine.evaluator import PolicyEvaluator


def _evaluator_with(policies, **kwargs):
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.order_by.return_value.all.return_value = (
        policies
    )
    return PolicyEvaluator(db=mock_db, **kwargs)


def _policy(**overrides):
    defaults = dict(
        id=1,
        name="Test policy",
        priority=10,
        enabled=True,
        action="BLOCK",
        conditions={"category": "PII", "min_confidence": 0.9},
    )
    defaults.update(overrides)
    return Policy(**defaults)


def test_policy_evaluator_block():
    evaluator = _evaluator_with([_policy()])
    findings = [
        {
            "category": "PII",
            "confidence": 0.95,
            "detector_source": "regex",
            "evidence": "***",
        }
    ]
    user = User(id=1, email="test@example.com", role="EMPLOYEE")
    assert evaluator.evaluate(findings, risk_score=0.2, user=user) == "BLOCK"


def test_policy_evaluator_no_match():
    evaluator = _evaluator_with([_policy()])
    findings = [
        {
            "category": "PII",
            "confidence": 0.5,
            "detector_source": "regex",
            "evidence": "***",
        }
    ]
    user = User(id=1, email="test@example.com", role="EMPLOYEE")
    assert evaluator.evaluate(findings, risk_score=0.2, user=user) == "ALLOW"


@pytest.mark.parametrize("action,expected", [
    ("BLOCK", "BLOCK"),
    ("REVIEW", "REVIEW"),
    ("SANITIZE", "SANITIZE"),
    ("WARN", "WARN"),
    ("ALLOW", "ALLOW"),
])
def test_all_supported_actions_are_returned(action, expected):
    """Test that each action type can be returned when it's the most restrictive.
    With deny-overrides, the most restrictive action wins. For ALLOW to win,
    the default must also be ALLOW (risk_score below low threshold)."""
    # Use low risk score so default action is ALLOW
    evaluator = _evaluator_with(
        [
            _policy(
                action=action,
                conditions={"category": "PII", "min_confidence": 0.5},
            )
        ],
        low_risk_threshold=0.8,  # High threshold so 0.6 is below low
        high_risk_threshold=0.9,
    )
    findings = [{"category": "PII", "confidence": 0.6, "detector_source": "test"}]
    user = User(id=1, email="test@example.com", role="EMPLOYEE")
    assert evaluator.evaluate(findings, risk_score=0.6, user=user) == expected


def test_role_only_policy_is_a_catch_all_for_that_role():
    evaluator = _evaluator_with(
        [_policy(action="WARN", conditions={"role": "EMPLOYEE"})]
    )
    user = User(id=1, email="test@example.com", role="EMPLOYEE")
    assert evaluator.evaluate([], risk_score=0.0, user=user) == "WARN"

    admin = User(id=2, email="admin@example.com", role="ADMIN")
    assert evaluator.evaluate([], risk_score=0.0, user=admin) == "ALLOW"


def test_category_list_matches_any_listed_category():
    evaluator = _evaluator_with(
        [
            _policy(
                action="BLOCK",
                conditions={"category": ["CREDENTIALS", "PII"], "min_confidence": 0.5},
            )
        ]
    )
    findings = [{"category": "CREDENTIALS", "confidence": 0.8, "detector_source": "x"}]
    user = User(id=1, email="test@example.com", role="EMPLOYEE")
    assert evaluator.evaluate(findings, risk_score=0.8, user=user) == "BLOCK"


def test_default_thresholds_come_from_constructor():
    evaluator = _evaluator_with([], low_risk_threshold=0.2, high_risk_threshold=0.6)
    user = User(id=1, email="test@example.com", role="EMPLOYEE")
    assert evaluator.evaluate([], risk_score=0.5, user=user) == "WARN"
    assert evaluator.evaluate([], risk_score=0.7, user=user) == "BLOCK"
