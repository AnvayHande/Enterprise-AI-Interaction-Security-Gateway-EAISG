import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from passlib.context import CryptContext

from database.config import DEFAULT_INSECURE_SECRET, settings

logger = logging.getLogger(__name__)

ALGORITHM = "HS256"

if settings.is_production:
    if (
        not settings.secret_key
        or settings.secret_key == DEFAULT_INSECURE_SECRET
        or len(settings.secret_key) < 32
    ):
        raise RuntimeError(
            "SECRET_KEY must be set to a random value of at least 32 characters in production."
        )
    SECRET_KEY = settings.secret_key
elif not settings.secret_key or settings.secret_key == DEFAULT_INSECURE_SECRET:
    # Development convenience without shipping a predictable signing key.
    # Tokens are invalidated on restart, which is acceptable outside production.
    SECRET_KEY = secrets.token_urlsafe(48)
    logger.warning(
        "No SECRET_KEY configured; generated an ephemeral development signing key."
    )
else:
    SECRET_KEY = settings.secret_key
ACCESS_TOKEN_EXPIRE_MINUTES = settings.access_token_expire_minutes
REFRESH_TOKEN_EXPIRE_DAYS = settings.refresh_token_expire_days

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return pwd_context.verify(plain_password, hashed_password)
    except (ValueError, TypeError):
        return False


def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode.update(
        {
            "exp": expire,
            "iat": datetime.now(timezone.utc),
            "type": "access",
        }
    )
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def create_refresh_token(data: dict) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    to_encode.update(
        {
            "exp": expire,
            "iat": datetime.now(timezone.utc),
            "type": "refresh",
            "jti": str(uuid.uuid4()),
        }
    )
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str, expected_type: Optional[str] = "access") -> Optional[dict]:
    try:
        decoded_data = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        return None

    # Tokens issued before this change had no "type"; treat them as access tokens.
    token_type = decoded_data.get("type", "access")
    if expected_type and token_type != expected_type:
        return None

    return decoded_data
