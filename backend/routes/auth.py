import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.schemas.auth import Token
from database.config import settings
from database.models import Session as DBSession
from database.models import User
from database.session import get_db
from security.auth import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_refresh_token,
    verify_password,
)
from security.dependencies import get_current_user

router = APIRouter()

# Small in-memory brute-force guard. For a multi-worker deployment this should
# live in Redis; it is deliberately conservative for the single-process MVP.
_LOGIN_ATTEMPTS: dict[str, tuple[int, float]] = {}
_LOGIN_WINDOW_SECONDS = 60
_LOGIN_MAX_ATTEMPTS = 10


class RefreshRequest(BaseModel):
    refresh_token: str


def _check_login_rate(request: Request) -> None:
    client = request.client.host if request.client else "unknown"
    now = time.time()
    attempts, window_start = _LOGIN_ATTEMPTS.get(client, (0, now))

    if now - window_start > _LOGIN_WINDOW_SECONDS:
        attempts, window_start = 0, now

    if attempts >= _LOGIN_MAX_ATTEMPTS:
        retry_after = max(1, int(_LOGIN_WINDOW_SECONDS - (now - window_start)))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please try again shortly.",
            headers={"Retry-After": str(retry_after)},
        )

    _LOGIN_ATTEMPTS[client] = (attempts + 1, window_start)


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


@router.post("/login", response_model=Token)
def login_for_access_token(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    _check_login_rate(request)

    user = db.query(User).filter(User.username == form_data.username).first()
    if not user or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive",
        )

    access_token = create_access_token({"sub": user.username, "role": user.role})
    refresh_token = create_refresh_token({"sub": user.username})
    refresh_token_hash = hash_refresh_token(refresh_token)

    db_session = DBSession(
        user_id=user.id,
        refresh_token=refresh_token_hash,
        expires_at=datetime.now(timezone.utc)
        + timedelta(days=settings.refresh_token_expire_days),
    )
    db.add(db_session)
    db.commit()

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "refresh_token": refresh_token,
    }


@router.post("/refresh", response_model=Token)
def refresh_access_token(payload: RefreshRequest, db: Session = Depends(get_db)):
    decoded = decode_token(payload.refresh_token, expected_type="refresh")
    if not decoded:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token",
        )

    refresh_token_hash = hash_refresh_token(payload.refresh_token)
    db_session = (
        db.query(DBSession)
        .filter(DBSession.refresh_token == refresh_token_hash)
        .first()
    )
    if not db_session:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has been revoked",
        )

    if _as_utc(db_session.expires_at) <= datetime.now(timezone.utc):
        db.delete(db_session)
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has expired",
        )

    user = db.get(User, db_session.user_id)
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User is no longer active",
        )

    access_token = create_access_token({"sub": user.username, "role": user.role})
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "refresh_token": payload.refresh_token,
    }


@router.post("/logout")
def logout(refresh_token: str, db: Session = Depends(get_db)):
    refresh_token_hash = hash_refresh_token(refresh_token)
    db_session = (
        db.query(DBSession).filter(DBSession.refresh_token == refresh_token_hash).first()
    )
    if db_session:
        db.delete(db_session)
        db.commit()
    return {"message": "Logged out successfully"}


@router.get("/me")
def get_me(current_user: User = Depends(get_current_user)):
    return {
        "id": current_user.id,
        "username": current_user.username,
        "email": current_user.email,
        "role": current_user.role,
        "department_id": current_user.department_id,
        "department_name": (
            current_user.department.name if current_user.department else "General"
        ),
        "is_active": current_user.is_active,
    }
