from typing import Any

from sqlalchemy.orm import Session

from database.models import SystemSetting

DEFAULT_RISK_WEIGHTS: dict[str, float] = {
    "boost_amount": 0.15,
    "max_score": 1.0,
    "low_risk_threshold": 0.40,
    "high_risk_threshold": 0.80,
}


def _clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


def get_risk_weights(db: Session) -> dict[str, float]:
    """Return validated risk weights, merging the stored setting over defaults."""
    weights = dict(DEFAULT_RISK_WEIGHTS)
    setting = db.query(SystemSetting).filter(SystemSetting.key == "risk_weights").first()

    if setting and isinstance(setting.value, dict):
        for key in DEFAULT_RISK_WEIGHTS:
            if key not in setting.value:
                continue
            try:
                weights[key] = float(setting.value[key])
            except (TypeError, ValueError):
                continue

    weights["boost_amount"] = _clamp(weights["boost_amount"], 0.0, 1.0)
    weights["max_score"] = _clamp(weights["max_score"], 0.1, 1.0)
    weights["low_risk_threshold"] = _clamp(weights["low_risk_threshold"], 0.0, 1.0)
    weights["high_risk_threshold"] = _clamp(weights["high_risk_threshold"], 0.0, 1.0)

    if weights["low_risk_threshold"] >= weights["high_risk_threshold"]:
        weights["low_risk_threshold"] = DEFAULT_RISK_WEIGHTS["low_risk_threshold"]
        weights["high_risk_threshold"] = DEFAULT_RISK_WEIGHTS["high_risk_threshold"]

    return weights


def clean_risk_weights(payload: dict[str, Any]) -> dict[str, float]:
    """Validate an admin-supplied payload before persisting it."""
    cleaned = dict(DEFAULT_RISK_WEIGHTS)
    for key in DEFAULT_RISK_WEIGHTS:
        if key in payload:
            try:
                cleaned[key] = float(payload[key])
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{key} must be a number") from exc

    cleaned["boost_amount"] = _clamp(cleaned["boost_amount"], 0.0, 1.0)
    cleaned["max_score"] = _clamp(cleaned["max_score"], 0.1, 1.0)
    cleaned["low_risk_threshold"] = _clamp(cleaned["low_risk_threshold"], 0.0, 1.0)
    cleaned["high_risk_threshold"] = _clamp(cleaned["high_risk_threshold"], 0.0, 1.0)

    if cleaned["low_risk_threshold"] >= cleaned["high_risk_threshold"]:
        raise ValueError("low_risk_threshold must be lower than high_risk_threshold")

    return cleaned
