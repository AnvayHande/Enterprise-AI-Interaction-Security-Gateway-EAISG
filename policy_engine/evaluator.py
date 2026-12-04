from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from core.risk_settings import DEFAULT_RISK_WEIGHTS
from database.models import Policy, User

VALID_ACTIONS = {"ALLOW", "WARN", "BLOCK", "SANITIZE", "REVIEW"}


class PolicyEvaluator:
    def __init__(
        self,
        db: Session,
        low_risk_threshold: float = DEFAULT_RISK_WEIGHTS["low_risk_threshold"],
        high_risk_threshold: float = DEFAULT_RISK_WEIGHTS["high_risk_threshold"],
    ):
        self.db = db
        self.low_risk_threshold = low_risk_threshold
        self.high_risk_threshold = high_risk_threshold

    def _get_default_action(self, risk_score: float) -> str:
        if risk_score > self.high_risk_threshold:
            return "BLOCK"
        if risk_score > self.low_risk_threshold:
            return "WARN"
        return "ALLOW"

    @staticmethod
    def _condition_matches(
        conditions: Dict[str, Any], findings: List[Dict[str, Any]]
    ) -> bool:
        if not conditions:
            # A policy with no conditions is an explicit catch-all.
            return True

        category = conditions.get("category")
        min_confidence = float(conditions.get("min_confidence", 0.0))

        if category is None and "min_confidence" not in conditions:
            # Role/department-only policies apply regardless of findings.
            return True

        for finding in findings:
            confidence = float(finding.get("confidence", 0.0))
            finding_category = str(finding.get("category", "")).upper()

            if category is not None:
                if isinstance(category, (list, tuple, set)):
                    allowed_categories = {str(value).upper() for value in category}
                    category_matches = finding_category in allowed_categories
                else:
                    category_matches = finding_category == str(category).upper()
            else:
                # min_confidence on its own means "any finding above the bar".
                category_matches = True

            if category_matches and confidence >= min_confidence:
                return True

        return False

    def evaluate(
        self,
        findings: List[Dict[str, Any]],
        risk_score: float,
        user: User,
    ) -> str:
        final_action = self._get_default_action(risk_score)

        policies = (
            self.db.query(Policy)
            .filter(Policy.enabled.is_(True))
            .order_by(Policy.priority.desc(), Policy.id.asc())
            .all()
        )

        for policy in policies:
            conditions = policy.conditions or {}

            required_role = conditions.get("role")
            if required_role and (user.role or "").upper() != str(required_role).upper():
                continue

            required_department = conditions.get("department_id")
            if required_department and user.department_id != required_department:
                continue

            if not self._condition_matches(conditions, findings):
                continue

            action = str(policy.action or "").upper()
            if action in VALID_ACTIONS:
                return action

        return final_action
