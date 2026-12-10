from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.models import Finding, Policy, PolicyVersion, Request


class PolicyConflictError(Exception):
    pass


class PolicyManager:
    def __init__(self, db: Session):
        self.db = db

    def check_conflicts(
        self,
        conditions: Dict[str, Any],
        action: str,
        priority: int,
        exclude_policy_id: Optional[int] = None,
    ) -> List[str]:
        conflicts: List[str] = []
        query = self.db.query(Policy).filter(Policy.enabled.is_(True))
        if exclude_policy_id:
            query = query.filter(Policy.id != exclude_policy_id)

        existing_policies = query.order_by(Policy.priority.desc()).all()
        for existing in existing_policies:
            if existing.conditions == conditions:
                if existing.action != action:
                    conflicts.append(
                        f"Direct contradiction with Policy '{existing.name}' "
                        f"(ID {existing.id}): same conditions but action is "
                        f"{existing.action}."
                    )
                else:
                    conflicts.append(
                        f"Redundant policy: '{existing.name}' (ID {existing.id}) "
                        "already has the same conditions and action."
                    )

            if existing.priority > priority:
                is_subset = True
                for key, value in (existing.conditions or {}).items():
                    if conditions.get(key) != value:
                        is_subset = False
                        break
                if is_subset and existing.conditions != conditions:
                    conflicts.append(
                        f"Unreachable policy: higher-priority policy "
                        f"'{existing.name}' (ID {existing.id}) is broader and "
                        "will trigger first."
                    )

        return conflicts

    def _snapshot(
        self,
        policy: Policy,
        changed_by_user_id: int,
        conditions: Dict[str, Any],
        action: str,
    ) -> None:
        self.db.add(
            PolicyVersion(
                policy_id=policy.id,
                conditions=conditions,
                action=action,
                changed_by=changed_by_user_id,
            )
        )

    def create_policy(
        self,
        name: str,
        conditions: Dict[str, Any],
        action: str,
        priority: int,
        changed_by_user_id: int,
        description: str = "",
        enabled: bool = True,
        force: bool = False,
    ) -> Policy:
        if enabled:
            conflicts = self.check_conflicts(conditions, action, priority)
            if conflicts and not force:
                raise PolicyConflictError(" | ".join(conflicts))

        new_policy = Policy(
            name=name,
            description=description,
            priority=priority,
            conditions=conditions,
            action=action,
            enabled=enabled,
        )
        self.db.add(new_policy)
        try:
            self.db.flush()
        except IntegrityError as exc:
            self.db.rollback()
            raise PolicyConflictError(
                f"A policy named '{name}' already exists."
            ) from exc

        self._snapshot(new_policy, changed_by_user_id, conditions, action)
        self.db.commit()
        self.db.refresh(new_policy)
        return new_policy

    def update_policy(
        self,
        policy_id: int,
        changed_by_user_id: int,
        updates: Dict[str, Any],
        force: bool = False,
    ) -> Policy:
        policy = self.db.get(Policy, policy_id)
        if not policy:
            raise LookupError("Policy not found")

        prospective_conditions = updates.get("conditions", policy.conditions)
        prospective_action = updates.get("action", policy.action)
        prospective_priority = updates.get("priority", policy.priority)
        prospective_enabled = updates.get("enabled", policy.enabled)

        decision_fields_changed = any(
            key in updates for key in ("conditions", "action", "priority", "enabled")
        )
        if prospective_enabled and decision_fields_changed:
            conflicts = self.check_conflicts(
                prospective_conditions,
                prospective_action,
                prospective_priority,
                exclude_policy_id=policy.id,
            )
            if conflicts and not force:
                raise PolicyConflictError(" | ".join(conflicts))

        for key, value in updates.items():
            setattr(policy, key, value)

        self._snapshot(
            policy,
            changed_by_user_id,
            prospective_conditions,
            prospective_action,
        )
        try:
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            raise PolicyConflictError(
                "Another policy already uses that name."
            ) from exc
        self.db.refresh(policy)
        return policy

    def delete_policy(self, policy_id: int) -> Dict[str, Any]:
        policy = self.db.get(Policy, policy_id)
        if not policy:
            raise LookupError("Policy not found")
        # Return the info needed for audit before deleting
        policy_info = {"name": policy.name, "action": policy.action}
        self.db.delete(policy)
        self.db.commit()
        return policy_info

    def simulate(
        self, conditions: Dict[str, Any], action: str, lookback_days: int = 7
    ) -> Dict[str, Any]:
        cutoff_date = datetime.now(timezone.utc) - timedelta(days=lookback_days)
        historical_requests = (
            self.db.query(Request).filter(Request.created_at >= cutoff_date).all()
        )

        simulation_results = {
            "total_requests_evaluated": len(historical_requests),
            "would_change_to_allow": 0,
            "would_change_to_warn": 0,
            "would_change_to_block": 0,
            "would_change_to_sanitize": 0,
            "would_change_to_review": 0,
            "unchanged": 0,
            "affected_request_ids": [],
        }
        change_key = f"would_change_to_{action.lower()}"
        if change_key not in simulation_results:
            simulation_results[change_key] = 0

        category = conditions.get("category")
        if isinstance(category, (list, tuple, set)):
            categories = {str(value).upper() for value in category}
        elif category is None:
            categories = None
        else:
            categories = {str(category).upper()}
        minimum = float(conditions.get("min_confidence", 0.0))

        for request in historical_requests:
            owner = request.user
            required_role = conditions.get("role")
            if required_role and (
                not owner or owner.role.upper() != str(required_role).upper()
            ):
                continue

            required_department = conditions.get("department_id")
            if required_department and (
                not owner or owner.department_id != required_department
            ):
                continue

            findings = [
                {
                    "category": finding.category,
                    "confidence": finding.confidence,
                }
                for finding in request.findings
            ]

            if categories is None and "min_confidence" not in conditions:
                matched = True
            else:
                matched = any(
                    (
                        categories is None
                        or str(finding["category"]).upper() in categories
                    )
                    and float(finding["confidence"]) >= minimum
                    for finding in findings
                )

            if matched and action != request.final_action:
                simulation_results[change_key] += 1
                simulation_results["affected_request_ids"].append(request.id)
            else:
                simulation_results["unchanged"] += 1

        return simulation_results
