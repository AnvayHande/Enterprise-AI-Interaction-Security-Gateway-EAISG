import pytest

from core.risk_settings import (
    DEFAULT_RISK_WEIGHTS,
    clean_risk_weights,
    get_risk_weights,
)
from database.models import SystemSetting


def test_defaults_when_no_setting(db_session):
    assert get_risk_weights(db_session) == DEFAULT_RISK_WEIGHTS


def test_stored_values_override_defaults(db_session):
    db_session.add(
        SystemSetting(
            key="risk_weights",
            value={
                "boost_amount": 0.25,
                "max_score": 0.9,
                "low_risk_threshold": 0.3,
                "high_risk_threshold": 0.7,
            },
        )
    )
    db_session.commit()

    weights = get_risk_weights(db_session)
    assert weights["boost_amount"] == 0.25
    assert weights["max_score"] == 0.9
    assert weights["low_risk_threshold"] == 0.3
    assert weights["high_risk_threshold"] == 0.7


def test_invalid_stored_values_fall_back_safely(db_session):
    db_session.add(
        SystemSetting(
            key="risk_weights",
            value={"boost_amount": "not-a-number", "high_risk_threshold": 5},
        )
    )
    db_session.commit()

    weights = get_risk_weights(db_session)
    assert weights["boost_amount"] == DEFAULT_RISK_WEIGHTS["boost_amount"]
    assert weights["high_risk_threshold"] == 1.0


def test_clean_weights_rejects_inverted_thresholds():
    with pytest.raises(ValueError):
        clean_risk_weights(
            {"low_risk_threshold": 0.9, "high_risk_threshold": 0.5}
        )


def test_clean_weights_clamps_values():
    cleaned = clean_risk_weights(
        {
            "boost_amount": 5,
            "max_score": 0,
            "low_risk_threshold": -1,
            "high_risk_threshold": 2,
        }
    )
    assert cleaned["boost_amount"] == 1.0
    assert cleaned["max_score"] == 0.1
    assert cleaned["low_risk_threshold"] == 0.0
    assert cleaned["high_risk_threshold"] == 1.0
