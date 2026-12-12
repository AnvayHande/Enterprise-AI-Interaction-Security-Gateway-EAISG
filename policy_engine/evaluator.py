from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from core.risk_settings import DEFAULT_RISK_WEIGHTS
from database.models import AIDestination, Policy, User

# Action priority: higher value = more restrictive (deny-overrides)
ACTION_PRIORITY = {
    "BLOCK": 5,
    "REVIEW": 4,
    "SANITIZE": 3,
    "WARN": 2,
    "ALLOW": 1,
}

VALID_ACTIONS = set(ACTION_PRIORITY.keys())

# Hard-deny categories that can NEVER be overridden by ALLOW policies
HARD_DENY_CATEGORIES = {
    "PRIVATE_KEY",
    "AWS_ACCESS_KEY",
    "AWS_SECRET_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GOOGLE_API_KEY",
    "STRIPE_API_KEY",
    "GITHUB_TOKEN",
    "SLACK_TOKEN",
    "GENERIC_BEARER_TOKEN",
    "JWT_TOKEN",
    "US_SSN",
    "CREDIT_CARD",
}

# Categories that indicate credentials
CREDENTIAL_CATEGORIES = {
    "AWS_ACCESS_KEY", "AWS_SECRET_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
    "GOOGLE_API_KEY", "STRIPE_API_KEY", "GITHUB_TOKEN", "SLACK_TOKEN",
    "GENERIC_API_KEY_CONTEXT", "GENERIC_BEARER_TOKEN", "JWT_TOKEN",
    "GENERIC_PASSWORD", "PRIVATE_KEY",
}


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
        conditions: Dict[str, Any], 
        findings: List[Dict[str, Any]],
        destination: Optional[AIDestination] = None,
    ) -> bool:
        if not conditions:
            # A policy with no conditions is an explicit catch-all.
            return True

        category = conditions.get("category")
        min_confidence = float(conditions.get("min_confidence", 0.0))

        if category is None and "min_confidence" not in conditions:
            # Role/department-only policies apply regardless of findings.
            return True

        # Check destination-aware conditions
        if destination is not None:
            required_trust_level = conditions.get("trust_level")
            if required_trust_level:
                if destination.trust_level != required_trust_level:
                    return False

            required_destination_id = conditions.get("destination_id")
            if required_destination_id and destination.id != required_destination_id:
                return False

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

    def _has_hard_deny_finding(self, findings: List[Dict[str, Any]]) -> bool:
        """Check if any finding is in the hard-deny list."""
        for finding in findings:
            category = str(finding.get("category", "")).upper()
            if category in HARD_DENY_CATEGORIES:
                return True
        return False

    def _has_credential_finding(self, findings: List[Dict[str, Any]]) -> bool:
        """Check if any finding is a credential type."""
        for finding in findings:
            category = str(finding.get("category", "")).upper()
            if category in CREDENTIAL_CATEGORIES:
                return True
        return False

    def _get_matching_policies(
        self, 
        findings: List[Dict[str, Any]], 
        user: User,
        destination: Optional[AIDestination] = None,
    ) -> List[Policy]:
        """Get all policies that match the request, ordered by priority."""
        return (
            self.db.query(Policy)
            .filter(Policy.enabled.is_(True))
            .order_by(Policy.priority.desc(), Policy.id.asc())
            .all()
        )

    def evaluate(
        self,
        findings: List[Dict[str, Any]],
        risk_score: float,
        user: User,
        destination: Optional[AIDestination] = None,
    ) -> str:
        """
        Evaluate policies using deny-overrides:
        - Most restrictive matching action wins (BLOCK > REVIEW > SANITIZE > WARN > ALLOW)
        - Hard-deny categories (private keys, cloud credentials) can NEVER be overridden by ALLOW
        - Destination-aware conditions (trust_level, destination_id) are supported
        """
        final_action = self._get_default_action(risk_score)
        
        # Check for hard-deny findings early
        has_hard_deny = self._has_hard_deny_finding(findings)
        has_credential = self._has_credential_finding(findings)

        policies = self._get_matching_policies(findings, user, destination)
        
        best_action = final_action
        best_priority = ACTION_PRIORITY.get(final_action, 0)

        for policy in policies:
            conditions = policy.conditions or {}

            required_role = conditions.get("role")
            if required_role and (user.role or "").upper() != str(required_role).upper():
                continue

            required_department = conditions.get("department_id")
            if required_department and user.department_id != required_department:
                continue

            if not self._condition_matches(conditions, findings, destination):
                continue

            action = str(policy.action or "").upper()
            if action not in VALID_ACTIONS:
                continue

            # Deny-overrides: track the most restrictive action
            action_priority = ACTION_PRIORITY.get(action, 0)
            if action_priority > best_priority:
                best_action = action
                best_priority = action_priority

        # Hard-deny protection: if hard-deny category found, ALLOW policies cannot override
        # But explicit REVIEW/BLOCK/SANITIZE/WARN policies are respected (deny-overrides)
        if has_hard_deny and best_action == "ALLOW":
            # Escalate to at least WARN for hard-deny findings
            best_action = "WARN"
            best_priority = ACTION_PRIORITY["WARN"]
        
        # Additional protection: credentials should never be ALLOWed
        if has_credential and best_action == "ALLOW":
            best_action = "WARN"
            best_priority = ACTION_PRIORITY["WARN"]

        return best_action
