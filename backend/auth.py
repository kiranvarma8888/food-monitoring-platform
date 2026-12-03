import hmac
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import text

from backend.database import engine, is_sqlite

# Password hasher using Argon2id
ph = PasswordHasher()

ENVIRONMENT = os.getenv("ENVIRONMENT", "development").strip().lower()
IS_PRODUCTION = ENVIRONMENT == "production"

_env_secret = os.getenv("JWT_SECRET_KEY", "").strip()
if IS_PRODUCTION:
    if not _env_secret or len(_env_secret) < 32 or _env_secret == "freshguard-ultra-secure-key-32-chars-minimum-2026":
        raise RuntimeError(
            "FATAL: A strong JWT_SECRET_KEY (>= 32 chars) must be configured in production."
        )
    SECRET_KEY = _env_secret
else:
    SECRET_KEY = _env_secret or "freshguard-dev-only-secret-key-change-in-production-2026"

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_HOURS = int(os.getenv("ACCESS_TOKEN_EXPIRE_HOURS", "24"))

COOKIE_NAME = "access_token"
CSRF_COOKIE_NAME = "fg_csrf_token"

ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ALLOWED_ORIGINS",
        "http://127.0.0.1:5500,http://localhost:5500,"
        "http://127.0.0.1:3000,http://localhost:3000,"
        "http://127.0.0.1:8000,http://localhost:8000,"
        "http://127.0.0.1:8080,http://localhost:8080",
    ).split(",")
    if origin.strip()
]

ALLOWED_ROLES = [
    "Consumer",
    "Retail Manager",
    "Warehouse Operator",
    "Food Quality Inspector",
    "Administrator",
]

SELF_REGISTER_ROLES = [
    "Consumer",
    "Retail Manager",
    "Warehouse Operator",
    "Food Quality Inspector",
]


def hash_password(password: str) -> str:
    """Hash a password using Argon2id."""
    return ph.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> tuple[bool, bool]:
    """
    Verify a password against an Argon2 hash.
    Returns (is_valid, needs_rehash).
    """
    if not hashed_password or not plain_password:
        return False, False

    if hashed_password.startswith("$argon2"):
        try:
            ph.verify(hashed_password, plain_password)
            needs_rehash = ph.check_needs_rehash(hashed_password)
            return True, needs_rehash
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False, False

    return False, False


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def create_access_token(
    user_id: int,
    role: str,
    email: str,
    expires_delta: Optional[timedelta] = None,
) -> tuple[str, str]:
    """
    Create a signed JWT access token and persist a revocable server-side session.
    Returns (encoded_jwt, jti).
    """
    now = _utc_now()
    expire = now + (expires_delta if expires_delta is not None else timedelta(hours=ACCESS_TOKEN_EXPIRE_HOURS))
    jti = uuid.uuid4().hex

    # Persist session record using naive UTC timestamp (formatted string on SQLite to avoid py3.14 adapter deprecation)
    exp_naive = expire.astimezone(timezone.utc).replace(tzinfo=None)
    exp_db_val = exp_naive.strftime("%Y-%m-%d %H:%M:%S") if is_sqlite else exp_naive
    with engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO user_sessions (user_id, jti, expires_at, revoked)
                VALUES (:uid, :jti, :exp, :rev)
            """),
            {
                "uid": user_id,
                "jti": jti,
                "exp": exp_db_val,
                "rev": 0 if is_sqlite else False,
            },
        )

    to_encode = {
        "sub": str(user_id),
        "user_id": user_id,
        "email": email,
        "role": role,
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    encoded = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded, jti


def revoke_session(jti: Optional[str]) -> None:
    """Revoke a specific session by JTI."""
    if not jti:
        return
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE user_sessions SET revoked = :rev WHERE jti = :jti"),
            {"rev": 1 if is_sqlite else True, "jti": jti},
        )


def revoke_all_user_sessions(user_id: int, except_jti: Optional[str] = None) -> None:
    """Revoke all sessions belonging to a user (optionally keeping one session)."""
    with engine.begin() as conn:
        if except_jti:
            conn.execute(
                text("UPDATE user_sessions SET revoked = :rev WHERE user_id = :uid AND jti != :jti"),
                {"rev": 1 if is_sqlite else True, "uid": user_id, "jti": except_jti},
            )
        else:
            conn.execute(
                text("UPDATE user_sessions SET revoked = :rev WHERE user_id = :uid"),
                {"rev": 1 if is_sqlite else True, "uid": user_id},
            )


def extract_token_from_request(request: Request) -> tuple[Optional[str], bool]:
    """
    Extract token from HttpOnly cookie (primary) or Authorization header.
    Returns (token, from_cookie).
    """
    cookie_token = request.cookies.get(COOKIE_NAME)
    if cookie_token:
        if cookie_token.startswith("Bearer "):
            cookie_token = cookie_token[7:].strip()
        return cookie_token, True

    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        return auth_header[7:].strip(), False

    return None, False


def set_auth_cookie(response, token: str) -> str:
    """Set HttpOnly auth cookie and matching double-submit CSRF cookie. Returns csrf_token."""
    max_age = ACCESS_TOKEN_EXPIRE_HOURS * 3600
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=IS_PRODUCTION,
        max_age=max_age,
        path="/",
    )
    csrf_token = secrets.token_urlsafe(32)
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=False,
        samesite="lax",
        secure=IS_PRODUCTION,
        max_age=max_age,
        path="/",
    )
    return csrf_token


def clear_auth_cookie(response) -> None:
    """Clear HttpOnly authentication cookie and CSRF cookie on logout."""
    response.delete_cookie(
        key=COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=IS_PRODUCTION,
    )
    response.delete_cookie(
        key=CSRF_COOKIE_NAME,
        path="/",
        httponly=False,
        samesite="lax",
        secure=IS_PRODUCTION,
    )


def _validate_csrf_if_needed(request: Request, from_cookie: bool) -> None:
    """
    Enforce Origin/Sec-Fetch-Site and double-submit CSRF token validation on
    cookie-authenticated state-changing requests.
    """
    if not from_cookie:
        return
    if request.method.upper() not in {"POST", "PUT", "DELETE", "PATCH"}:
        return

    sec_fetch_site = (request.headers.get("Sec-Fetch-Site") or "").strip().lower()
    if sec_fetch_site == "cross-site":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cross-site state-changing request blocked by CSRF policy.",
        )

    origin = (request.headers.get("Origin") or "").strip()
    referer = (request.headers.get("Referer") or "").strip()

    if origin:
        if origin not in ALLOWED_ORIGINS:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Request origin is not permitted.",
            )
        # Allow same-origin Swagger UI (/docs, /redoc) without custom header
        is_swagger = referer.endswith("/docs") or referer.endswith("/redoc")
        if not is_swagger:
            cookie_csrf = request.cookies.get(CSRF_COOKIE_NAME)
            header_csrf = request.headers.get("X-CSRF-Token")
            if cookie_csrf and (not header_csrf or not hmac.compare_digest(cookie_csrf, header_csrf)):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Invalid or missing CSRF token.",
                )
    elif referer:
        # Validate referer starts with one of the allowed origins
        if not any(referer.startswith(allowed) for allowed in ALLOWED_ORIGINS):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Request referer is not permitted.",
            )


async def get_current_user(request: Request) -> dict:
    """FastAPI dependency: Authenticates user via session cookie/JWT and verifies active DB session."""
    token, from_cookie = extract_token_from_request(request)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please log in.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    _validate_csrf_if_needed(request, from_cookie)

    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id_str = payload.get("sub")
        jti = payload.get("jti")
        if not user_id_str or not jti:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token claims.",
            )
        user_id = int(user_id_str)
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has expired. Please log in again.",
        )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate authentication credentials.",
        )

    with engine.begin() as conn:
        row = conn.execute(
            text("""
                SELECT
                    u.user_id, u.full_name, u.email, u.role, u.phone, u.is_active, u.created_at,
                    s.jti, s.expires_at, s.revoked
                FROM user_sessions s
                INNER JOIN users u ON u.user_id = s.user_id
                WHERE s.jti = :jti AND u.user_id = :uid
            """),
            {"jti": jti, "uid": user_id},
        ).mappings().first()

    if not row:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session is invalid or has been terminated.",
        )

    if bool(row["revoked"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has been logged out or revoked.",
        )

    exp_val = row["expires_at"]
    if isinstance(exp_val, str):
        exp_dt = datetime.fromisoformat(exp_val)
    else:
        exp_dt = exp_val
    if exp_dt.tzinfo is None:
        exp_dt = exp_dt.replace(tzinfo=timezone.utc)
    if exp_dt <= _utc_now():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has expired. Please log in again.",
        )

    if not bool(row["is_active"]):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is deactivated. Contact an administrator.",
        )

    created_at = row["created_at"]
    if created_at and hasattr(created_at, "isoformat"):
        created_at = created_at.isoformat()

    return {
        "user_id": row["user_id"],
        "full_name": row["full_name"],
        "email": row["email"],
        "role": row["role"],
        "phone": row["phone"],
        "is_active": bool(row["is_active"]),
        "created_at": created_at,
        "jti": row["jti"],
    }


async def get_optional_user(request: Request) -> Optional[dict]:
    """FastAPI dependency: Returns current user if authenticated, else None."""
    try:
        return await get_current_user(request)
    except HTTPException:
        return None


def require_roles(*allowed_roles: str):
    """FastAPI dependency factory: Enforces server-side Role-Based Access Control."""
    def role_dependency(current_user: dict = Depends(get_current_user)):
        if current_user["role"] not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Access forbidden: User role '{current_user['role']}' does not have "
                    f"sufficient permission. Required: {', '.join(allowed_roles)}"
                ),
            )
        return current_user

    return role_dependency
