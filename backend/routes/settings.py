import re
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from core.cache import get_cached_risk_weights, invalidate_policy_cache
from core.risk_settings import clean_risk_weights, get_risk_weights
from database.models import AIDestination, AuditLog, Department, SystemSetting, User, Session as DBSession
from database.session import get_db
from security.auth import get_password_hash
from security.dependencies import get_current_user, require_role

router = APIRouter()

USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{3,50}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
VALID_ROLES = {"ADMIN", "ANALYST", "EMPLOYEE"}
VALID_TRUST_LEVELS = {"INTERNAL", "PARTNER", "PUBLIC"}


def _audit(
    db: Session,
    actor: User,
    event_type: str,
    target_id: Any,
    metadata: Dict[str, Any],
) -> None:
    db.add(
        AuditLog(
            event_type=event_type,
            actor_id=actor.id,
            target_id=str(target_id),
            meta_data=metadata,
        )
    )


def _validate_new_password(password: str) -> str:
    password = password.strip()
    if len(password) < 8:
        raise HTTPException(
            status_code=400, detail="Password must be at least 8 characters long"
        )
    return password


def _get_department(db: Session, department_id: Optional[int]) -> Optional[Department]:
    if not department_id:
        return None
    department = db.get(Department, department_id)
    if not department:
        raise HTTPException(status_code=400, detail="Department not found")
    return department


def _active_admin_count(db: Session) -> int:
    return (
        db.query(User)
        .filter(User.role == "ADMIN", User.is_active.is_(True))
        .count()
    )


def _would_create_fallback_cycle(db: Session, destination_id: int, new_fallback_id: Optional[int]) -> bool:
    """Check if setting fallback_destination_id would create a cycle."""
    if not new_fallback_id or new_fallback_id == destination_id:
        return new_fallback_id == destination_id
    
    visited = set()
    current_id = new_fallback_id
    while current_id:
        if current_id == destination_id:
            return True
        if current_id in visited:
            return True
        visited.add(current_id)
        current = db.get(AIDestination, current_id)
        if not current:
            break
        current_id = current.fallback_destination_id
    return False


# --- AI Destinations ---


@router.get("/destinations")
def list_destinations(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return db.query(AIDestination).order_by(AIDestination.id.asc()).all()


@router.post("/destinations", status_code=status.HTTP_201_CREATED)
def create_destination(
    payload: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(["ADMIN"])),
):
    name = str(payload.get("name", "")).strip()
    provider = str(payload.get("provider", "")).strip()
    trust_level = str(payload.get("trust_level", "PUBLIC")).strip().upper()

    if not name or not provider:
        raise HTTPException(status_code=400, detail="name and provider are required")
    if trust_level not in VALID_TRUST_LEVELS:
        raise HTTPException(status_code=400, detail="Invalid trust_level")
    if db.query(AIDestination).filter(AIDestination.name == name).first():
        raise HTTPException(status_code=400, detail="Destination name already exists")

    fallback_destination_id = payload.get("fallback_destination_id")
    if fallback_destination_id and not db.get(
        AIDestination, fallback_destination_id
    ):
        raise HTTPException(status_code=400, detail="Fallback destination not found")
    # Note: cycle check for create happens after flush when we have the ID.
    # We'll check after creating the destination object.

    destination = AIDestination(
        name=name,
        provider=provider,
        trust_level=trust_level,
        fallback_destination_id=fallback_destination_id,
        base_url=payload.get("base_url"),
        api_version=payload.get("api_version"),
        is_active=bool(payload.get("is_active", True)),
    )
    db.add(destination)
    db.flush()
    
    if _would_create_fallback_cycle(db, destination.id, fallback_destination_id):
        db.rollback()
        raise HTTPException(status_code=400, detail="Fallback configuration would create a cycle")

    _audit(
        db,
        current_user,
        "DESTINATION_CREATED",
        destination.id,
        {"name": name, "provider": provider, "trust_level": trust_level},
    )
    db.commit()
    db.refresh(destination)
    return destination


@router.put("/destinations/{destination_id}")
def update_destination(
    destination_id: int,
    payload: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(["ADMIN"])),
):
    destination = db.get(AIDestination, destination_id)
    if not destination:
        raise HTTPException(status_code=404, detail="Destination not found")

    if "name" in payload:
        name = str(payload["name"]).strip()
        if not name:
            raise HTTPException(status_code=400, detail="name cannot be empty")
        duplicate = (
            db.query(AIDestination)
            .filter(
                AIDestination.name == name,
                AIDestination.id != destination_id,
            )
            .first()
        )
        if duplicate:
            raise HTTPException(status_code=400, detail="Destination name already exists")
        destination.name = name

    if "provider" in payload:
        provider = str(payload["provider"]).strip()
        if not provider:
            raise HTTPException(status_code=400, detail="provider cannot be empty")
        destination.provider = provider

    if "trust_level" in payload:
        trust_level = str(payload["trust_level"]).strip().upper()
        if trust_level not in VALID_TRUST_LEVELS:
            raise HTTPException(status_code=400, detail="Invalid trust_level")
        destination.trust_level = trust_level

    if "fallback_destination_id" in payload:
        fallback = payload["fallback_destination_id"]
        if fallback and not db.get(AIDestination, fallback):
            raise HTTPException(status_code=400, detail="Fallback destination not found")
        if _would_create_fallback_cycle(db, destination_id, fallback):
            raise HTTPException(status_code=400, detail="Fallback configuration would create a cycle")
        destination.fallback_destination_id = fallback

    if "base_url" in payload:
        destination.base_url = payload["base_url"]
    if "api_version" in payload:
        destination.api_version = payload["api_version"]
    if "is_active" in payload:
        destination.is_active = bool(payload["is_active"])

    _audit(
        db,
        current_user,
        "DESTINATION_UPDATED",
        destination_id,
        {"changes": sorted(payload.keys())},
    )
    db.commit()
    db.refresh(destination)
    return destination


@router.delete("/destinations/{destination_id}")
def delete_destination(
    destination_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(["ADMIN"])),
):
    destination = db.get(AIDestination, destination_id)
    if not destination:
        raise HTTPException(status_code=404, detail="Destination not found")

    name = destination.name
    try:
        db.delete(destination)
        _audit(
            db,
            current_user,
            "DESTINATION_DELETED",
            destination_id,
            {"name": name},
        )
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail="Destination is in use and cannot be deleted",
        ) from exc

    return {"status": "success", "message": "Destination deleted"}


# --- User Management ---


def _serialise_user(user: User) -> Dict[str, Any]:
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "role": user.role,
        "department_id": user.department_id,
        "department_name": user.department.name if user.department else "General",
        "is_active": user.is_active,
        "created_at": user.created_at,
    }


@router.get("/users")
def list_users(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(["ADMIN"])),
):
    users = db.query(User).order_by(User.id.asc()).all()
    return [_serialise_user(user) for user in users]


@router.post("/users", status_code=status.HTTP_201_CREATED)
def create_user(
    payload: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(["ADMIN"])),
):
    username = str(payload.get("username", "")).strip()
    email = str(payload.get("email", "")).strip()
    password = str(payload.get("password", ""))
    role = str(payload.get("role", "EMPLOYEE")).strip().upper()
    department_id = payload.get("department_id")

    if not USERNAME_RE.fullmatch(username):
        raise HTTPException(
            status_code=400,
            detail="Username must be 3-50 characters (letters, numbers, . _ -)",
        )
    if not EMAIL_RE.fullmatch(email):
        raise HTTPException(status_code=400, detail="Invalid email address")
    if role not in VALID_ROLES:
        raise HTTPException(status_code=400, detail="Invalid role")
    password = _validate_new_password(password)
    department = _get_department(db, department_id)

    existing = (
        db.query(User)
        .filter((User.username == username) | (User.email == email))
        .first()
    )
    if existing:
        raise HTTPException(status_code=400, detail="Username or email already exists")

    new_user = User(
        username=username,
        email=email,
        hashed_password=get_password_hash(password),
        role=role,
        department_id=department.id if department else None,
        is_active=True,
    )
    db.add(new_user)
    db.flush()
    _audit(
        db,
        current_user,
        "USER_CREATED",
        new_user.id,
        {"username": username, "role": role},
    )
    db.commit()
    db.refresh(new_user)
    return _serialise_user(new_user)


@router.put("/users/{user_id}")
def update_user(
    user_id: int,
    payload: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(["ADMIN"])),
):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.id == current_user.id:
        if "role" in payload and str(payload["role"]).upper() != "ADMIN":
            raise HTTPException(
                status_code=400, detail="You cannot remove your own admin role"
            )
        if "is_active" in payload and not bool(payload["is_active"]):
            raise HTTPException(
                status_code=400, detail="You cannot deactivate your own account"
            )

    if "role" in payload:
        role = str(payload["role"]).strip().upper()
        if role not in VALID_ROLES:
            raise HTTPException(status_code=400, detail="Invalid role")
        if (
            user.role == "ADMIN"
            and role != "ADMIN"
            and user.is_active
            and _active_admin_count(db) <= 1
        ):
            raise HTTPException(
                status_code=400, detail="At least one active admin is required"
            )
        user.role = role

    if "department_id" in payload:
        department = _get_department(db, payload["department_id"])
        user.department_id = department.id if department else None

    if "is_active" in payload:
        is_active = bool(payload["is_active"])
        if (
            not is_active
            and user.role == "ADMIN"
            and user.is_active
            and _active_admin_count(db) <= 1
        ):
            raise HTTPException(
                status_code=400, detail="At least one active admin is required"
            )
        user.is_active = is_active

    if payload.get("password"):
        user.hashed_password = get_password_hash(
            _validate_new_password(str(payload["password"]))
        )

    _audit(
        db,
        current_user,
        "USER_UPDATED",
        user_id,
        {"changes": sorted(payload.keys())},
    )
    db.commit()
    db.refresh(user)
    return _serialise_user(user)


@router.delete("/users/{user_id}")
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(["ADMIN"])),
):
    if current_user.id == user_id:
        raise HTTPException(status_code=400, detail="Cannot delete your own account")

    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if (
        user.role == "ADMIN"
        and user.is_active
        and _active_admin_count(db) <= 1
    ):
        raise HTTPException(
            status_code=400, detail="At least one active admin is required"
        )

    # Deactivate instead of hard delete to preserve audit history and avoid FK issues.
    user.is_active = False
    # Revoke all sessions for this user.
    db.query(DBSession).filter(DBSession.user_id == user_id).delete()
    
    _audit(
        db,
        current_user,
        "USER_DEACTIVATED",
        user_id,
        {"username": user.username},
    )
    db.commit()
    return {"status": "success", "message": f"User {user.username} deactivated"}


# --- Departments ---


@router.get("/departments")
def list_departments(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return db.query(Department).order_by(Department.name.asc()).all()


@router.post("/departments", status_code=status.HTTP_201_CREATED)
def create_department(
    payload: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(["ADMIN"])),
):
    name = str(payload.get("name", "")).strip()
    if not name:
        raise HTTPException(status_code=400, detail="Department name is required")

    existing = db.query(Department).filter(Department.name == name).first()
    if existing:
        return existing

    department = Department(name=name)
    db.add(department)
    db.flush()
    _audit(
        db,
        current_user,
        "DEPARTMENT_CREATED",
        department.id,
        {"name": name},
    )
    db.commit()
    db.refresh(department)
    return department


# --- Risk Weights ---


@router.get("/risk-weights")
def read_risk_weights(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return get_cached_risk_weights(db)


@router.put("/risk-weights")
def update_risk_weights(
    payload: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(["ADMIN"])),
):
    try:
        clean_values = clean_risk_weights(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    setting = (
        db.query(SystemSetting).filter(SystemSetting.key == "risk_weights").first()
    )
    if not setting:
        setting = SystemSetting(key="risk_weights", value=clean_values)
        db.add(setting)
    else:
        setting.value = clean_values

    _audit(
        db,
        current_user,
        "RISK_WEIGHTS_UPDATED",
        "risk_weights",
        clean_values,
    )
    invalidate_policy_cache()
    db.commit()
    return clean_values
