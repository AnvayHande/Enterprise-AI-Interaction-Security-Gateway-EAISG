from typing import Any, Dict, List, Literal, Optional, Union

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from core.cache import get_cached_policies, invalidate_policy_cache
from database.models import AuditLog, Policy, User
from database.session import get_db
from policy_engine.manager import PolicyConflictError, PolicyManager
from security.dependencies import get_current_user, require_role

router = APIRouter()

PolicyAction = Literal["ALLOW", "WARN", "BLOCK", "SANITIZE", "REVIEW"]


class PolicyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=500)
    priority: int = 0
    enabled: bool = True
    conditions: Dict[str, Any] = Field(default_factory=dict)
    action: PolicyAction


class PolicyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    description: Optional[str] = Field(default=None, max_length=500)
    priority: Optional[int] = None
    enabled: Optional[bool] = None
    conditions: Optional[Dict[str, Any]] = None
    action: Optional[PolicyAction] = None


def _validate_conditions(conditions: Dict[str, Any]) -> Dict[str, Any]:
    allowed = {"category", "min_confidence", "role", "department_id"}
    unknown = set(conditions) - allowed
    if unknown:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown policy condition(s): {', '.join(sorted(unknown))}",
        )

    cleaned: Dict[str, Any] = {}

    if "category" in conditions:
        category = conditions["category"]
        if isinstance(category, str):
            if not category.strip():
                raise HTTPException(status_code=400, detail="category cannot be empty")
            cleaned["category"] = category.strip().upper()
        elif isinstance(category, list) and category and all(
            isinstance(item, str) and item.strip() for item in category
        ):
            cleaned["category"] = [item.strip().upper() for item in category]
        else:
            raise HTTPException(
                status_code=400,
                detail="category must be a string or a non-empty list of strings",
            )

    if "min_confidence" in conditions:
        try:
            minimum = float(conditions["min_confidence"])
        except (TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=400, detail="min_confidence must be a number"
            ) from exc
        if not 0.0 <= minimum <= 1.0:
            raise HTTPException(
                status_code=400, detail="min_confidence must be between 0 and 1"
            )
        cleaned["min_confidence"] = minimum

    if "role" in conditions:
        role = str(conditions["role"]).strip().upper()
        if role not in {"ADMIN", "ANALYST", "EMPLOYEE"}:
            raise HTTPException(status_code=400, detail="Invalid role condition")
        cleaned["role"] = role

    if "department_id" in conditions:
        try:
            department_id = int(conditions["department_id"])
        except (TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=400, detail="department_id must be an integer"
            ) from exc
        if department_id < 1:
            raise HTTPException(
                status_code=400, detail="department_id must be positive"
            )
        cleaned["department_id"] = department_id

    return cleaned


def _audit(
    db: Session,
    user: User,
    event_type: str,
    policy_id: int,
    metadata: Dict[str, Any],
) -> None:
    db.add(
        AuditLog(
            event_type=event_type,
            actor_id=user.id,
            target_id=str(policy_id),
            meta_data=metadata,
        )
    )


@router.get("/")
def list_policies(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(["ADMIN", "ANALYST"])),
):
    return get_cached_policies(db)


@router.post("/", status_code=status.HTTP_201_CREATED)
def create_policy(
    payload: PolicyCreate,
    force: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(["ADMIN"])),
):
    # force=true requires explicit approval - for now, log audit alert
    if force:
        from backend.services.webhook import WebhookDispatcher
        WebhookDispatcher().dispatch_critical_alert(
            event_type="POLICY_FORCE_CREATE",
            user_id=current_user.id,
            details={
                "policy_name": payload.name,
                "action": payload.action,
                "conditions": payload.conditions,
                "forced_by": current_user.username,
            },
        )

    conditions = _validate_conditions(payload.conditions)
    manager = PolicyManager(db)

    try:
        policy = manager.create_policy(
            name=payload.name.strip(),
            description=payload.description or "",
            priority=payload.priority,
            conditions=conditions,
            action=payload.action,
            enabled=payload.enabled,
            changed_by_user_id=current_user.id,
            force=force,
        )
    except PolicyConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    _audit(
        db,
        current_user,
        "POLICY_CREATED",
        policy.id,
        {"name": policy.name, "action": policy.action, "conditions": conditions, "forced": force},
    )
    invalidate_policy_cache()
    db.commit()
    return policy


@router.put("/{policy_id}")
def update_policy(
    policy_id: int,
    payload: PolicyUpdate,
    force: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(["ADMIN"])),
):
    # force=true requires explicit approval - log audit alert
    if force:
        from backend.services.webhook import WebhookDispatcher
        WebhookDispatcher().dispatch_critical_alert(
            event_type="POLICY_FORCE_UPDATE",
            user_id=current_user.id,
            details={
                "policy_id": policy_id,
                "forced_by": current_user.username,
                "changes": list(payload.model_dump(exclude_unset=True).keys()),
            },
        )

    updates = payload.model_dump(exclude_unset=True)
    if "conditions" in updates:
        updates["conditions"] = _validate_conditions(updates["conditions"])
    if "name" in updates and updates["name"] is not None:
        updates["name"] = updates["name"].strip()

    manager = PolicyManager(db)
    try:
        policy = manager.update_policy(
            policy_id,
            changed_by_user_id=current_user.id,
            updates=updates,
            force=force,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PolicyConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    _audit(
        db,
        current_user,
        "POLICY_UPDATED",
        policy.id,
        {"name": policy.name, "action": policy.action, "changes": list(updates), "forced": force},
    )
    invalidate_policy_cache()
    db.commit()
    return policy


@router.delete("/{policy_id}")
def delete_policy(
    policy_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(["ADMIN"])),
):
    manager = PolicyManager(db)
    try:
        policy_info = manager.delete_policy(policy_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    from backend.services.webhook import WebhookDispatcher
    WebhookDispatcher().dispatch_critical_alert(
        event_type="POLICY_DELETED",
        user_id=current_user.id,
        details={
            "policy_id": policy_id,
            "deleted_by": current_user.username,
            "policy_name": policy_info.get("name"),
        },
    )

    _audit(
        db,
        current_user,
        "POLICY_DELETED",
        policy_id,
        policy_info,
    )
    invalidate_policy_cache()
    db.commit()
    return {"status": "success", "message": "Policy deleted"}
