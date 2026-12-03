import io
import logging
import re
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text

from backend.auth import (
    ALLOWED_ORIGINS,
    ALLOWED_ROLES,
    COOKIE_NAME,
    CSRF_COOKIE_NAME,
    SECRET_KEY,
    ALGORITHM,
    SELF_REGISTER_ROLES,
    clear_auth_cookie,
    create_access_token,
    extract_token_from_request,
    get_current_user,
    hash_password,
    require_roles,
    revoke_all_user_sessions,
    revoke_session,
    set_auth_cookie,
    verify_password,
)
from backend.database import engine, is_sqlite
from backend.predictor import predict_image
from backend.shelf_life_service import predict_shelf_life
import jwt

logger = logging.getLogger("freshguard.api")

# ==========================================================
# FastAPI Application
# ==========================================================

app = FastAPI(
    title="FreshGuard – Food Freshness Monitoring API",
    description="AI-Powered Food Freshness Monitoring, SAM2 Segmentation & Multi-User Platform API",
    version="2.0.0",
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(_request: Request, exc: Exception):
    logger.exception("Unhandled server exception: %s", exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "An internal server error occurred."},
    )


# ==========================================================
# CORS Configuration (Explicit Origins for Credentialed Auth)
# ==========================================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
    allow_headers=["Content-Type", "Authorization", "X-CSRF-Token"],
)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if request.url.path.startswith(("/auth/", "/users", "/settings")):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


# ==========================================================
# Directories & Frontend Mount
# ==========================================================

BASE_DIR = Path(__file__).resolve().parent.parent
UPLOAD_FOLDER = (BASE_DIR / "uploads").resolve()
UPLOAD_FOLDER.mkdir(exist_ok=True)

ML_OUTPUT_FOLDER = (BASE_DIR / "ml_model" / "outputs").resolve()
ML_OUTPUT_FOLDER.mkdir(parents=True, exist_ok=True)

FRONTEND_FOLDER = BASE_DIR / "frontend"
if FRONTEND_FOLDER.exists():
    app.mount(
        "/frontend",
        StaticFiles(directory=str(FRONTEND_FOLDER), html=True),
        name="frontend",
    )


# ==========================================================
# Constants & Pydantic Schemas
# ==========================================================

ALLOWED_CATEGORIES = {
    "Fruits",
    "Vegetables",
    "Dairy Products",
    "Meat & Poultry",
    "Seafood",
    "Bakery Products",
    "Packaged Foods",
    "Beverages",
}

ALLOWED_MIME_TYPES = {"image/jpeg", "image/png", "image/webp", "image/jpg"}
ALLOWED_PIL_FORMATS = {"JPEG", "PNG", "WEBP"}
MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB

PHONE_REGEX = re.compile(r"^\+?[0-9\s\-()]{7,20}$")
EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$")


class RegisterInput(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=100)
    email: str = Field(..., max_length=100)
    password: str = Field(..., min_length=8, max_length=128)
    phone: Optional[str] = Field(None, max_length=25)
    role: Optional[str] = "Consumer"

    @field_validator("full_name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Full name must be at least 2 characters.")
        return cleaned

    @field_validator("password")
    @classmethod
    def validate_password(cls, v: str) -> str:
        if not v or v.isspace() or len(v) < 8:
            raise ValueError("Password must be at least 8 non-whitespace characters.")
        return v

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return None
        cleaned = v.strip()
        if not PHONE_REGEX.match(cleaned):
            raise ValueError("Invalid phone number format.")
        return cleaned


class LoginInput(BaseModel):
    email: str = Field(..., min_length=3, max_length=100)
    password: str = Field(..., min_length=1, max_length=128)


class ProfileUpdateInput(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=100)
    email: Optional[str] = Field(None, max_length=100)
    phone: Optional[str] = Field(None, max_length=25)

    @field_validator("full_name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Full name must be at least 2 characters.")
        return cleaned

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return None
        cleaned = v.strip()
        if not PHONE_REGEX.match(cleaned):
            raise ValueError("Invalid phone number format.")
        return cleaned


class ChangePasswordInput(BaseModel):
    old_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, v: str) -> str:
        if not v or v.isspace() or len(v) < 8:
            raise ValueError("New password must be at least 8 non-whitespace characters.")
        return v


class AdminCreateUserInput(RegisterInput):
    role: str = "Consumer"
    is_active: bool = True


class RoleUpdateInput(BaseModel):
    role: str


class UserStatusUpdateInput(BaseModel):
    is_active: bool


class InventoryInput(BaseModel):
    food_name: str = Field(..., min_length=1, max_length=100)
    category: str = Field(..., max_length=50)
    batch_number: Optional[str] = Field(None, max_length=50)
    quantity: int = Field(..., ge=0)
    manufacture_date: Optional[str] = None
    expiry_date: Optional[str] = None
    storage_location: Optional[str] = Field(None, max_length=80)
    packaging_type: Optional[str] = Field(None, max_length=60)
    storage_temperature: Optional[float] = None
    storage_humidity: Optional[float] = Field(None, ge=0, le=100)

    @field_validator("food_name")
    @classmethod
    def validate_food_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Food name cannot be blank.")
        return cleaned

    @field_validator("category")
    @classmethod
    def validate_category(cls, v: str) -> str:
        cleaned = v.strip()
        if cleaned not in ALLOWED_CATEGORIES:
            raise ValueError(f"Invalid category. Must be one of: {', '.join(sorted(ALLOWED_CATEGORIES))}")
        return cleaned

    @field_validator("manufacture_date", "expiry_date")
    @classmethod
    def validate_date_str(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not str(v).strip():
            return None
        cleaned = str(v).strip()
        try:
            date.fromisoformat(cleaned)
        except ValueError:
            raise ValueError("Dates must be in YYYY-MM-DD format.")
        return cleaned


class SettingsUpdateInput(BaseModel):
    email_notifications: bool = True
    freshness_alerts: bool = True
    expiry_alerts: bool = True
    storage_alerts: bool = True
    critical_limit_temp: float = Field(5.0, ge=-40.0, le=60.0)
    critical_limit_humidity: float = Field(80.0, ge=0.0, le=100.0)


class AlertStateUpdateInput(BaseModel):
    read: Optional[bool] = None
    dismissed: Optional[bool] = None


class ShelfLifeInput(BaseModel):
    Food_Type: str
    Variety: str = "Standard"
    Initial_Weight_g: float = 500.0
    Current_Weight_g: float = 480.0
    Weight_Loss_percent: float = 4.0
    Storage_Temperature_C: float = 4.0
    Relative_Humidity_percent: float = 70.0
    Storage_Day: float = 1.0
    Storage_Hours: float = 24.0
    CO2_ppm: float = 400.0
    Ethylene_ppm: float = 0.1
    Firmness: float = 8.0
    Color_L: float = 50.0
    Color_a: float = 10.0
    Color_b: float = 20.0
    pH: float = 4.5
    TSS_Brix: float = 12.0
    Mold_Present: int = 0
    Bruising: int = 0
    Wrinkling: int = 0
    Discoloration: int = 0
    Yellowing: int = 0
    Browning: int = 0
    Rot: int = 0
    Wilting: int = 0
    Sprouting: int = 0
    Odor_Change: int = 0
    Freshness_Score: float = 80.0
    Spoilage_Score: float = 20.0


# ==========================================================
# Helpers
# ==========================================================

def normalize_confidence_ratio(confidence: Optional[float]) -> float:
    """Normalize confidence to [0.0, 1.0] regardless of whether DB stored 0-1 or 0-100."""
    val = float(confidence or 0.0)
    if val > 1.0:
        val = val / 100.0
    return max(0.0, min(1.0, val))


def calculate_freshness_score(status_val: Optional[str], confidence: Optional[float]) -> Optional[float]:
    """Convert ML prediction status & confidence into a 0-100 freshness score."""
    st = (status_val or "Not Scanned").strip()
    if st in ("Not Scanned", "Unknown", ""):
        return None

    confidence_pct = normalize_confidence_ratio(confidence) * 100.0
    if st in ("Fresh", "Good", "Acceptable"):
        return round(confidence_pct, 2)
    if st in ("Spoiled", "Near Spoilage"):
        return round(100.0 - confidence_pct, 2)
    if st == "Warning":
        return round(confidence_pct, 2)
    return None


def validate_email_format(email: str) -> bool:
    return bool(EMAIL_REGEX.match(email.strip()))


def _validate_inventory_dates(mfg: Optional[str], exp: Optional[str]) -> None:
    if mfg and exp and date.fromisoformat(exp) < date.fromisoformat(mfg):
        raise HTTPException(
            status_code=400,
            detail="Expiry date cannot be earlier than manufacture date.",
        )


def _format_dates(record: dict, keys: tuple[str, ...]) -> dict:
    for date_key in keys:
        val = record.get(date_key)
        if val is not None and hasattr(val, "isoformat"):
            record[date_key] = val.isoformat()
    return record


def _artifact_urls_for_prediction(prediction_id: Optional[int], rotten_out: Optional[str], rotten_mask: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    if not prediction_id:
        return None, None
    out_url = f"/predictions/{prediction_id}/artifact/rotten" if rotten_out else None
    mask_url = f"/predictions/{prediction_id}/artifact/mask" if rotten_mask else None
    return out_url, mask_url


def _resolve_safe_path(base_dir: Path, raw_path: str) -> Optional[Path]:
    """Resolve path safely ensuring it stays within base_dir."""
    if not raw_path:
        return None
    p = Path(raw_path)
    if not p.is_absolute():
        p = (BASE_DIR / p).resolve()
    else:
        p = p.resolve()
    try:
        if not p.is_relative_to(base_dir.resolve()):
            return None
    except AttributeError:
        if str(base_dir.resolve()) not in str(p):
            return None
    return p


def _public_user_dict(user_row: dict) -> dict:
    created = user_row.get("created_at")
    if created and hasattr(created, "isoformat"):
        created = created.isoformat()
    return {
        "user_id": user_row["user_id"],
        "full_name": user_row["full_name"],
        "email": user_row["email"],
        "role": user_row["role"],
        "phone": user_row.get("phone"),
        "is_active": bool(user_row.get("is_active", True)),
        "created_at": created,
    }


def _compute_zone_status(zone: dict) -> dict:
    t = float(zone["current_temp"])
    tmin, tmax = float(zone["target_temp_min"]), float(zone["target_temp_max"])
    h = float(zone["current_humidity"])
    hmin, hmax = float(zone["target_humidity_min"]), float(zone["target_humidity_max"])

    if t > tmax + 2.0 or t < tmin - 2.0:
        temp_status = "Critical"
    elif t > tmax or t < tmin:
        temp_status = "Warning"
    else:
        temp_status = "Optimal"

    if h > hmax + 10.0 or h < hmin - 10.0:
        hum_status = "Critical"
    elif h > hmax or h < hmin:
        hum_status = "Warning"
    else:
        hum_status = "Optimal"

    compliance = 100
    if temp_status == "Warning":
        compliance -= 12
    elif temp_status == "Critical":
        compliance -= 30
    if hum_status == "Warning":
        compliance -= 10
    elif hum_status == "Critical":
        compliance -= 20

    risk = "Low" if compliance >= 85 else ("Medium" if compliance >= 70 else "High")
    return {
        "zone_name": zone["zone_name"],
        "target_temp_min": tmin,
        "target_temp_max": tmax,
        "target_humidity_min": hmin,
        "target_humidity_max": hmax,
        "current_temp": t,
        "current_humidity": h,
        "air_circulation": zone["air_circulation"],
        "light_exposure": zone["light_exposure"],
        "temp_status": temp_status,
        "humidity_status": hum_status,
        "compliance_score": max(0, compliance),
        "risk_level": risk,
    }


# ==========================================================
# General Endpoints
# ==========================================================

@app.get("/", tags=["General"])
def home():
    return {
        "message": "Food Freshness Monitoring API is running!",
        "version": "2.0.0",
        "documentation": "/docs",
    }


@app.get("/health", tags=["General"])
def health():
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT 1"))
        return {
            "status": "ok",
            "database": "connected",
            "backend": "healthy",
        }
    except Exception as e:
        logger.error("Health check database failure: %s", e)
        return JSONResponse(
            status_code=503,
            content={"status": "error", "database": "unavailable"},
        )


# ==========================================================
# Authentication & Profile Endpoints
# ==========================================================

@app.post("/auth/register", tags=["Authentication"])
def register(data: RegisterInput, response: Response):
    """Register a new user account with Argon2 hashing and HttpOnly session cookie."""
    email = data.email.strip().lower()
    if not validate_email_format(email):
        raise HTTPException(status_code=400, detail="Invalid email address format.")

    requested_role = (data.role or "Consumer").strip()
    if requested_role not in SELF_REGISTER_ROLES:
        requested_role = "Consumer"

    pwd_hash = hash_password(data.password)

    try:
        with engine.begin() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM users WHERE LOWER(email) = :email"),
                {"email": email},
            ).scalar()
            if exists:
                raise HTTPException(status_code=400, detail="An account with this email already exists.")

            params = {
                "name": data.full_name,
                "email": email,
                "pwd": pwd_hash,
                "role": requested_role,
                "phone": data.phone,
                "active": 1 if is_sqlite else True,
            }

            if is_sqlite:
                result = conn.execute(
                    text("""
                        INSERT INTO users (full_name, email, password_hash, role, phone, is_active)
                        VALUES (:name, :email, :pwd, :role, :phone, :active)
                    """),
                    params,
                )
                user_id = result.lastrowid
            else:
                result = conn.execute(
                    text("""
                        INSERT INTO users (full_name, email, password_hash, role, phone, is_active)
                        VALUES (:name, :email, :pwd, :role, :phone, :active)
                        RETURNING user_id
                    """),
                    params,
                )
                user_id = result.scalar_one()

            user_row = conn.execute(
                text("""
                    SELECT user_id, full_name, email, role, phone, is_active, created_at
                    FROM users WHERE user_id = :uid
                """),
                {"uid": user_id},
            ).mappings().first()

        user_dict = _public_user_dict(dict(user_row))
        token, _jti = create_access_token(user_id, requested_role, email)
        csrf_token = set_auth_cookie(response, token)

        return {
            "message": "Registration successful",
            "user": user_dict,
            "csrf_token": csrf_token,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Registration failed: %s", e)
        raise HTTPException(status_code=500, detail="Registration failed due to a server error.")


@app.post("/auth/login", tags=["Authentication"])
def login(data: LoginInput, response: Response):
    """Authenticate user with Argon2 verification and issue revocable HttpOnly session cookie."""
    email = data.email.strip().lower()

    try:
        with engine.begin() as conn:
            row = conn.execute(
                text("""
                    SELECT user_id, full_name, email, password_hash, role, phone, is_active, created_at
                    FROM users WHERE LOWER(email) = :email
                """),
                {"email": email},
            ).mappings().first()

            if not row:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid email or password.",
                )

            if not bool(row["is_active"]):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Account is deactivated. Please contact an administrator.",
                )

            is_valid, needs_upgrade = verify_password(data.password, row["password_hash"])
            if not is_valid:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid email or password.",
                )

            if needs_upgrade:
                upgraded_hash = hash_password(data.password)
                conn.execute(
                    text("UPDATE users SET password_hash = :h WHERE user_id = :uid"),
                    {"h": upgraded_hash, "uid": row["user_id"]},
                )

        user_dict = _public_user_dict(dict(row))
        token, _jti = create_access_token(row["user_id"], row["role"], row["email"])
        csrf_token = set_auth_cookie(response, token)

        return {
            "message": "Login successful",
            "user": user_dict,
            "csrf_token": csrf_token,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Login failed: %s", e)
        raise HTTPException(status_code=500, detail="Login failed due to a server error.")


@app.post("/auth/logout", tags=["Authentication"])
def logout(request: Request, response: Response):
    """Invalidate active server-side session and clear HttpOnly authentication cookie."""
    token, _from_cookie = extract_token_from_request(request)
    if token:
        try:
            payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
            revoke_session(payload.get("jti"))
        except Exception:
            pass
    clear_auth_cookie(response)
    return {"message": "Logged out successfully"}


@app.get("/auth/me", tags=["Authentication"])
def get_me(request: Request, current_user: dict = Depends(get_current_user)):
    """Retrieve the currently authenticated user's profile."""
    safe_user = {k: v for k, v in current_user.items() if k != "jti"}
    return {
        "user": safe_user,
        "csrf_token": request.cookies.get(CSRF_COOKIE_NAME),
    }


@app.put("/auth/me", tags=["Authentication"])
def update_me(data: ProfileUpdateInput, current_user: dict = Depends(get_current_user)):
    """Update the authenticated user's own profile (name, email, phone). Role cannot be changed here."""
    uid = current_user["user_id"]
    new_email = (data.email or current_user["email"]).strip().lower()
    if not validate_email_format(new_email):
        raise HTTPException(status_code=400, detail="Invalid email address format.")

    try:
        with engine.begin() as conn:
            if new_email != current_user["email"].lower():
                dup = conn.execute(
                    text("SELECT 1 FROM users WHERE LOWER(email) = :email AND user_id != :uid"),
                    {"email": new_email, "uid": uid},
                ).scalar()
                if dup:
                    raise HTTPException(status_code=400, detail="An account with this email already exists.")

            conn.execute(
                text("""
                    UPDATE users
                    SET full_name = :name, email = :email, phone = :phone
                    WHERE user_id = :uid
                """),
                {
                    "name": data.full_name,
                    "email": new_email,
                    "phone": data.phone,
                    "uid": uid,
                },
            )
            row = conn.execute(
                text("SELECT user_id, full_name, email, role, phone, is_active, created_at FROM users WHERE user_id = :uid"),
                {"uid": uid},
            ).mappings().first()

        return {"message": "Profile updated successfully", "user": _public_user_dict(dict(row))}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Profile update failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to update profile.")


@app.post("/auth/change-password", tags=["Authentication"])
def change_password(
    data: ChangePasswordInput,
    response: Response,
    current_user: dict = Depends(get_current_user),
):
    """Change user password, verify current password, invalidate old sessions, and issue a fresh session."""
    uid = current_user["user_id"]
    try:
        with engine.begin() as conn:
            stored_hash = conn.execute(
                text("SELECT password_hash FROM users WHERE user_id = :uid"),
                {"uid": uid},
            ).scalar()

            is_valid, _ = verify_password(data.old_password, stored_hash)
            if not is_valid:
                raise HTTPException(status_code=400, detail="Current password is incorrect.")

            new_hash = hash_password(data.new_password)
            conn.execute(
                text("UPDATE users SET password_hash = :h WHERE user_id = :uid"),
                {"h": new_hash, "uid": uid},
            )

        # Invalidate ALL prior sessions for this user, then issue a fresh session for current caller
        revoke_all_user_sessions(uid)
        new_token, _new_jti = create_access_token(uid, current_user["role"], current_user["email"])
        csrf_token = set_auth_cookie(response, new_token)

        return {
            "message": "Password changed successfully. Previous sessions have been invalidated.",
            "csrf_token": csrf_token,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Password change failed: %s", e)
        raise HTTPException(status_code=500, detail="Password change failed due to a server error.")


# ==========================================================
# User Management (Administrator Only)
# ==========================================================

@app.get("/users", tags=["User Management"])
def list_users(current_user: dict = Depends(require_roles("Administrator"))):
    """Administrator-only: List all registered platform users."""
    try:
        with engine.begin() as conn:
            rows = conn.execute(
                text("""
                    SELECT user_id, full_name, email, role, phone, is_active, created_at
                    FROM users ORDER BY user_id
                """)
            ).mappings().all()
        return {"users": [_public_user_dict(dict(r)) for r in rows]}
    except Exception as e:
        logger.exception("List users failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to retrieve users.")


@app.post("/users", status_code=201, tags=["User Management"])
def admin_create_user(
    data: AdminCreateUserInput,
    current_user: dict = Depends(require_roles("Administrator")),
):
    """Administrator-only: Create a new platform user with any valid role."""
    email = data.email.strip().lower()
    if not validate_email_format(email):
        raise HTTPException(status_code=400, detail="Invalid email address format.")
    role = data.role.strip()
    if role not in ALLOWED_ROLES:
        raise HTTPException(status_code=400, detail=f"Invalid role. Allowed roles: {', '.join(ALLOWED_ROLES)}")

    pwd_hash = hash_password(data.password)
    try:
        with engine.begin() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM users WHERE LOWER(email) = :email"),
                {"email": email},
            ).scalar()
            if exists:
                raise HTTPException(status_code=400, detail="An account with this email already exists.")

            params = {
                "name": data.full_name,
                "email": email,
                "pwd": pwd_hash,
                "role": role,
                "phone": data.phone,
                "active": (1 if data.is_active else 0) if is_sqlite else data.is_active,
            }
            if is_sqlite:
                res = conn.execute(
                    text("""
                        INSERT INTO users (full_name, email, password_hash, role, phone, is_active)
                        VALUES (:name, :email, :pwd, :role, :phone, :active)
                    """),
                    params,
                )
                uid = res.lastrowid
            else:
                res = conn.execute(
                    text("""
                        INSERT INTO users (full_name, email, password_hash, role, phone, is_active)
                        VALUES (:name, :email, :pwd, :role, :phone, :active)
                        RETURNING user_id
                    """),
                    params,
                )
                uid = res.scalar_one()

            row = conn.execute(
                text("SELECT user_id, full_name, email, role, phone, is_active, created_at FROM users WHERE user_id = :uid"),
                {"uid": uid},
            ).mappings().first()

        return {"message": "User created successfully", "user": _public_user_dict(dict(row))}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Admin create user failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to create user.")


@app.put("/users/{user_id}/role", tags=["User Management"])
def update_user_role(
    user_id: int,
    data: RoleUpdateInput,
    current_user: dict = Depends(require_roles("Administrator")),
):
    """Administrator-only: Modify role of a user."""
    new_role = data.role.strip()
    if new_role not in ALLOWED_ROLES:
        raise HTTPException(status_code=400, detail=f"Invalid role. Allowed roles: {', '.join(ALLOWED_ROLES)}")

    try:
        with engine.begin() as conn:
            target = conn.execute(
                text("SELECT user_id, role FROM users WHERE user_id = :uid"),
                {"uid": user_id},
            ).mappings().first()
            if not target:
                raise HTTPException(status_code=404, detail="User not found.")

            if target["role"] == "Administrator" and new_role != "Administrator":
                admin_count = conn.execute(
                    text("SELECT COUNT(*) FROM users WHERE role = 'Administrator'")
                ).scalar()
                if admin_count <= 1:
                    raise HTTPException(status_code=400, detail="Cannot demote the only remaining Administrator.")

            conn.execute(
                text("UPDATE users SET role = :role WHERE user_id = :uid"),
                {"role": new_role, "uid": user_id},
            )

        return {"message": "User role updated successfully", "user_id": user_id, "new_role": new_role}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Update user role failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to update user role.")


@app.patch("/users/{user_id}/status", tags=["User Management"])
def update_user_status(
    user_id: int,
    data: UserStatusUpdateInput,
    current_user: dict = Depends(require_roles("Administrator")),
):
    """Administrator-only: Activate or deactivate a user account."""
    if user_id == current_user["user_id"] and not data.is_active:
        raise HTTPException(status_code=400, detail="Cannot deactivate your own administrator account.")

    try:
        with engine.begin() as conn:
            target = conn.execute(
                text("SELECT user_id, role FROM users WHERE user_id = :uid"),
                {"uid": user_id},
            ).mappings().first()
            if not target:
                raise HTTPException(status_code=404, detail="User not found.")

            if target["role"] == "Administrator" and not data.is_active:
                active_admins = conn.execute(
                    text("SELECT COUNT(*) FROM users WHERE role = 'Administrator' AND is_active = :act"),
                    {"act": 1 if is_sqlite else True},
                ).scalar()
                if active_admins <= 1:
                    raise HTTPException(status_code=400, detail="Cannot deactivate the only active Administrator.")

            conn.execute(
                text("UPDATE users SET is_active = :act WHERE user_id = :uid"),
                {"act": (1 if data.is_active else 0) if is_sqlite else data.is_active, "uid": user_id},
            )

        if not data.is_active:
            revoke_all_user_sessions(user_id)

        return {"message": "User status updated", "user_id": user_id, "is_active": data.is_active}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Update user status failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to update user status.")


@app.delete("/users/{user_id}", tags=["User Management"])
def delete_user(
    user_id: int,
    current_user: dict = Depends(require_roles("Administrator")),
):
    """Administrator-only: Delete a user account."""
    if user_id == current_user["user_id"]:
        raise HTTPException(status_code=400, detail="Cannot delete your own administrator account.")

    try:
        with engine.begin() as conn:
            target = conn.execute(
                text("SELECT user_id FROM users WHERE user_id = :uid"),
                {"uid": user_id},
            ).scalar()
            if not target:
                raise HTTPException(status_code=404, detail="User not found.")

            conn.execute(text("DELETE FROM users WHERE user_id = :uid"), {"uid": user_id})

        return {"message": "User deleted successfully", "user_id": user_id}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Delete user failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to delete user.")


# ==========================================================
# Multi-User Inventory Endpoints
# ==========================================================

@app.get("/inventory", tags=["Inventory"])
def get_inventory(current_user: dict = Depends(get_current_user)):
    """Retrieve inventory items owned by the authenticated user (or all if Administrator)."""
    is_admin = current_user["role"] == "Administrator"
    uid = current_user["user_id"]

    try:
        with engine.begin() as conn:
            query = """
                SELECT
                    i.inventory_id,
                    i.user_id,
                    i.food_name,
                    i.category,
                    i.batch_number,
                    i.quantity,
                    i.manufacture_date,
                    i.expiry_date,
                    i.storage_location,
                    i.packaging_type,
                    i.storage_temperature,
                    i.storage_humidity,
                    i.created_at,
                    lp.prediction_id,
                    lp.food_category AS predicted_food_category,
                    COALESCE(lp.freshness_status, 'Not Scanned') AS freshness_status,
                    COALESCE(lp.confidence, 0) AS confidence,
                    lp.predicted_at AS prediction_date,
                    COALESCE(lp.rotten_regions, 0) AS rotten_regions,
                    COALESCE(lp.rotten_area_percent, 0) AS rotten_area_percent,
                    lp.rotten_output_path,
                    lp.rotten_mask_path
                FROM inventory i
                LEFT JOIN (
                    SELECT
                        fi.inventory_id,
                        p.prediction_id,
                        p.food_category,
                        p.freshness_status,
                        p.confidence,
                        p.predicted_at,
                        p.rotten_regions,
                        p.rotten_area_percent,
                        p.rotten_output_path,
                        p.rotten_mask_path,
                        ROW_NUMBER() OVER (
                            PARTITION BY fi.inventory_id
                            ORDER BY p.prediction_id DESC
                        ) AS rn
                    FROM food_images fi
                    INNER JOIN predictions p ON p.image_id = fi.image_id
                ) lp ON lp.inventory_id = i.inventory_id AND lp.rn = 1
            """
            params = {}
            if not is_admin:
                query += " WHERE i.user_id = :uid"
                params["uid"] = uid

            query += " ORDER BY i.inventory_id DESC"
            rows = conn.execute(text(query), params).mappings().all()

        inventory = []
        for row in rows:
            item = dict(row)
            status_val = item.get("freshness_status") or "Not Scanned"
            conf_ratio = normalize_confidence_ratio(item.get("confidence"))

            item["freshness_status"] = status_val
            item["confidence"] = round(conf_ratio, 4)
            item["freshness_score"] = calculate_freshness_score(status_val, conf_ratio)
            item["rotten_regions"] = int(item.get("rotten_regions") or 0)
            item["rotten_area_percent"] = float(item.get("rotten_area_percent") or 0.0)
            if item.get("storage_temperature") is not None:
                item["storage_temperature"] = float(item["storage_temperature"])
            if item.get("storage_humidity") is not None:
                item["storage_humidity"] = float(item["storage_humidity"])

            out_url, mask_url = _artifact_urls_for_prediction(
                item.get("prediction_id"),
                item.pop("rotten_output_path", None),
                item.pop("rotten_mask_path", None),
            )
            item["rotten_output_url"] = out_url
            item["rotten_mask_url"] = mask_url

            _format_dates(item, ("manufacture_date", "expiry_date", "created_at", "prediction_date"))
            inventory.append(item)

        return inventory
    except Exception as e:
        logger.exception("Get inventory failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to load inventory.")


@app.get("/inventory/{inventory_id}", tags=["Inventory"])
def get_inventory_item(inventory_id: int, current_user: dict = Depends(get_current_user)):
    """Retrieve a single inventory item verifying ownership."""
    is_admin = current_user["role"] == "Administrator"
    uid = current_user["user_id"]

    try:
        with engine.begin() as conn:
            query = """
                SELECT
                    i.inventory_id,
                    i.user_id,
                    i.food_name,
                    i.category,
                    i.batch_number,
                    i.quantity,
                    i.manufacture_date,
                    i.expiry_date,
                    i.storage_location,
                    i.packaging_type,
                    i.storage_temperature,
                    i.storage_humidity,
                    i.created_at,
                    lp.prediction_id,
                    lp.food_category AS predicted_food_category,
                    COALESCE(lp.freshness_status, 'Not Scanned') AS freshness_status,
                    COALESCE(lp.confidence, 0) AS confidence,
                    lp.predicted_at AS prediction_date,
                    COALESCE(lp.rotten_regions, 0) AS rotten_regions,
                    COALESCE(lp.rotten_area_percent, 0) AS rotten_area_percent,
                    lp.rotten_output_path,
                    lp.rotten_mask_path
                FROM inventory i
                LEFT JOIN (
                    SELECT
                        fi.inventory_id,
                        p.prediction_id,
                        p.food_category,
                        p.freshness_status,
                        p.confidence,
                        p.predicted_at,
                        p.rotten_regions,
                        p.rotten_area_percent,
                        p.rotten_output_path,
                        p.rotten_mask_path,
                        ROW_NUMBER() OVER (
                            PARTITION BY fi.inventory_id
                            ORDER BY p.prediction_id DESC
                        ) AS rn
                    FROM food_images fi
                    INNER JOIN predictions p ON p.image_id = fi.image_id
                ) lp ON lp.inventory_id = i.inventory_id AND lp.rn = 1
                WHERE i.inventory_id = :iid
            """
            params = {"iid": inventory_id}
            if not is_admin:
                query += " AND i.user_id = :uid"
                params["uid"] = uid

            row = conn.execute(text(query), params).mappings().first()
            if not row:
                raise HTTPException(
                    status_code=404,
                    detail="Inventory item not found or you do not have permission.",
                )

        data = dict(row)
        conf_ratio = normalize_confidence_ratio(data.get("confidence"))
        data["confidence"] = round(conf_ratio, 4)
        data["freshness_score"] = calculate_freshness_score(data["freshness_status"], conf_ratio)
        data["rotten_regions"] = int(data.get("rotten_regions") or 0)
        data["rotten_area_percent"] = float(data.get("rotten_area_percent") or 0.0)
        if data.get("storage_temperature") is not None:
            data["storage_temperature"] = float(data["storage_temperature"])
        if data.get("storage_humidity") is not None:
            data["storage_humidity"] = float(data["storage_humidity"])

        out_url, mask_url = _artifact_urls_for_prediction(
            data.get("prediction_id"),
            data.pop("rotten_output_path", None),
            data.pop("rotten_mask_path", None),
        )
        data["rotten_output_url"] = out_url
        data["rotten_mask_url"] = mask_url

        return _format_dates(data, ("manufacture_date", "expiry_date", "created_at", "prediction_date"))
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Get inventory item failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to retrieve inventory item.")


@app.post("/inventory", status_code=201, tags=["Inventory"])
def create_inventory(data: InventoryInput, current_user: dict = Depends(get_current_user)):
    """Create a new inventory item strictly bound to the authenticated user's ID."""
    _validate_inventory_dates(data.manufacture_date, data.expiry_date)
    uid = current_user["user_id"]

    params = {
        "uid": uid,
        "name": data.food_name,
        "cat": data.category,
        "batch": (data.batch_number or f"B{uuid.uuid4().hex[:6].upper()}").strip(),
        "qty": data.quantity,
        "mfg": data.manufacture_date,
        "exp": data.expiry_date,
        "loc": data.storage_location.strip() if data.storage_location else None,
        "pkg": data.packaging_type.strip() if data.packaging_type else None,
        "temp": data.storage_temperature,
        "hum": data.storage_humidity,
    }

    try:
        with engine.begin() as conn:
            if is_sqlite:
                result = conn.execute(
                    text("""
                        INSERT INTO inventory
                        (user_id, food_name, category, batch_number, quantity,
                         manufacture_date, expiry_date, storage_location, packaging_type,
                         storage_temperature, storage_humidity)
                        VALUES (:uid, :name, :cat, :batch, :qty, :mfg, :exp, :loc, :pkg, :temp, :hum)
                    """),
                    params,
                )
                inv_id = result.lastrowid
            else:
                result = conn.execute(
                    text("""
                        INSERT INTO inventory
                        (user_id, food_name, category, batch_number, quantity,
                         manufacture_date, expiry_date, storage_location, packaging_type,
                         storage_temperature, storage_humidity)
                        VALUES (:uid, :name, :cat, :batch, :qty, :mfg, :exp, :loc, :pkg, :temp, :hum)
                        RETURNING inventory_id
                    """),
                    params,
                )
                inv_id = result.scalar_one()

            inv_row = conn.execute(
                text("SELECT * FROM inventory WHERE inventory_id = :id"),
                {"id": inv_id},
            ).mappings().first()

        inv_dict = dict(inv_row)
        if inv_dict.get("storage_temperature") is not None:
            inv_dict["storage_temperature"] = float(inv_dict["storage_temperature"])
        if inv_dict.get("storage_humidity") is not None:
            inv_dict["storage_humidity"] = float(inv_dict["storage_humidity"])
        _format_dates(inv_dict, ("manufacture_date", "expiry_date", "created_at"))

        return {
            "message": "Inventory item created successfully",
            "inventory": inv_dict,
        }
    except Exception as e:
        logger.exception("Create inventory failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to create inventory item.")


@app.put("/inventory/{inventory_id}", tags=["Inventory"])
def update_inventory(
    inventory_id: int,
    data: InventoryInput,
    current_user: dict = Depends(get_current_user),
):
    """Update an existing inventory item ensuring ownership."""
    _validate_inventory_dates(data.manufacture_date, data.expiry_date)
    is_admin = current_user["role"] == "Administrator"
    uid = current_user["user_id"]

    params = {
        "name": data.food_name,
        "cat": data.category,
        "batch": data.batch_number.strip() if data.batch_number else None,
        "qty": data.quantity,
        "mfg": data.manufacture_date,
        "exp": data.expiry_date,
        "loc": data.storage_location.strip() if data.storage_location else None,
        "pkg": data.packaging_type.strip() if data.packaging_type else None,
        "temp": data.storage_temperature,
        "hum": data.storage_humidity,
        "iid": inventory_id,
    }
    if not is_admin:
        params["uid"] = uid

    try:
        with engine.begin() as conn:
            check_q = "SELECT inventory_id FROM inventory WHERE inventory_id = :iid"
            if not is_admin:
                check_q += " AND user_id = :uid"
            found = conn.execute(text(check_q), params).scalar()
            if not found:
                raise HTTPException(
                    status_code=404,
                    detail="Inventory item not found or you lack permission.",
                )

            conn.execute(
                text("""
                    UPDATE inventory
                    SET food_name = :name,
                        category = :cat,
                        batch_number = COALESCE(:batch, batch_number),
                        quantity = :qty,
                        manufacture_date = :mfg,
                        expiry_date = :exp,
                        storage_location = COALESCE(:loc, storage_location),
                        packaging_type = COALESCE(:pkg, packaging_type),
                        storage_temperature = COALESCE(:temp, storage_temperature),
                        storage_humidity = COALESCE(:hum, storage_humidity)
                    WHERE inventory_id = :iid
                """),
                params,
            )
            inv_row = conn.execute(
                text("SELECT * FROM inventory WHERE inventory_id = :iid"),
                {"iid": inventory_id},
            ).mappings().first()

        inv_dict = dict(inv_row)
        if inv_dict.get("storage_temperature") is not None:
            inv_dict["storage_temperature"] = float(inv_dict["storage_temperature"])
        if inv_dict.get("storage_humidity") is not None:
            inv_dict["storage_humidity"] = float(inv_dict["storage_humidity"])
        _format_dates(inv_dict, ("manufacture_date", "expiry_date", "created_at"))

        return {
            "message": "Inventory item updated successfully",
            "inventory": inv_dict,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Update inventory failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to update inventory item.")


@app.delete("/inventory/{inventory_id}", tags=["Inventory"])
def delete_inventory(inventory_id: int, current_user: dict = Depends(get_current_user)):
    """Delete an inventory item ensuring ownership."""
    is_admin = current_user["role"] == "Administrator"
    uid = current_user["user_id"]

    try:
        with engine.begin() as conn:
            check_q = "SELECT inventory_id FROM inventory WHERE inventory_id = :iid"
            params = {"iid": inventory_id}
            if not is_admin:
                check_q += " AND user_id = :uid"
                params["uid"] = uid

            found = conn.execute(text(check_q), params).scalar()
            if not found:
                raise HTTPException(
                    status_code=404,
                    detail="Inventory item not found or you lack permission.",
                )

            conn.execute(text("DELETE FROM inventory WHERE inventory_id = :iid"), {"iid": inventory_id})

        return {"message": "Inventory item deleted successfully", "inventory_id": inventory_id}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Delete inventory failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to delete inventory item.")


# ==========================================================
# ML Prediction with Image Security & Ownership Verification
# ==========================================================

@app.post("/predict", tags=["ML Pipeline"])
async def predict(
    file: UploadFile = File(...),
    inventory_id: Optional[int] = Query(None),
    inventory_id_form: Optional[int] = Form(None, alias="inventory_id"),
    current_user: dict = Depends(
        require_roles("Consumer", "Retail Manager", "Food Quality Inspector", "Administrator")
    ),
):
    """
    Execute 4-stage ML pipeline with strict image validation and ownership verification:
    1. YOLOv8 Food Detection
    2. SAM2 Promptable Segmentation
    3. 26-Class Freshness Classification
    4. Rotten Spot Detection & Area Percentage
    """
    target_inventory_id = inventory_id if inventory_id is not None else inventory_id_form
    if target_inventory_id is None:
        raise HTTPException(
            status_code=400,
            detail="inventory_id is required to attach a freshness prediction.",
        )

    is_admin = current_user["role"] == "Administrator"
    uid = current_user["user_id"]

    with engine.begin() as conn:
        inv_check = "SELECT inventory_id FROM inventory WHERE inventory_id = :iid"
        params = {"iid": target_inventory_id}
        if not is_admin:
            inv_check += " AND user_id = :uid"
            params["uid"] = uid

        item_exists = conn.execute(text(inv_check), params).scalar()
        if not item_exists:
            raise HTTPException(
                status_code=404,
                detail="Selected inventory item does not exist or you do not have permission to attach predictions to it.",
            )

    content_type = (file.content_type or "").lower()
    if content_type not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid file type '{content_type}'. Supported image formats: JPEG, PNG, WEBP.",
        )

    image_bytes = await file.read()
    if not image_bytes:
        raise HTTPException(status_code=400, detail="Uploaded image file is empty.")
    if len(image_bytes) > MAX_FILE_SIZE:
        raise HTTPException(status_code=400, detail="File size exceeds maximum allowable limit of 10MB.")

    # Validate actual image bytes and format (not just MIME header)
    try:
        with Image.open(io.BytesIO(image_bytes)) as pil_img:
            pil_format = pil_img.format
            pil_img.verify()
        if pil_format not in ALLOWED_PIL_FORMATS:
            raise HTTPException(status_code=400, detail="Unsupported image file signature.")
        with Image.open(io.BytesIO(image_bytes)) as pil_check:
            width, height = pil_check.size
            if width <= 0 or height <= 0:
                raise HTTPException(status_code=400, detail="Invalid image dimensions.")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=400, detail="File corrupted or invalid image content.")

    ext_map = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}
    safe_ext = ext_map.get(pil_format, ".jpg")
    artifact_uuid = uuid.uuid4().hex
    unique_filename = f"{artifact_uuid}{safe_ext}"
    image_path = (UPLOAD_FOLDER / unique_filename).resolve()

    if not image_path.is_relative_to(UPLOAD_FOLDER):
        raise HTTPException(status_code=400, detail="Invalid upload path.")

    with open(image_path, "wb") as buffer:
        buffer.write(image_bytes)

    persisted = False
    try:
        result = predict_image(str(image_path), artifact_id=artifact_uuid)

        food_category = result["food_category"]
        freshness_status = result["freshness_status"]
        confidence = float(result["confidence"])
        freshness_score = calculate_freshness_score(freshness_status, confidence)
        rotten_regions = int(result.get("rotten_regions", 0))
        rotten_area_percent = float(result.get("rotten_area_percent", 0.0))
        rotten_output_path = result.get("rotten_output_path")
        rotten_mask_path = result.get("rotten_mask_path")

        with engine.begin() as conn:
            if is_sqlite:
                img_res = conn.execute(
                    text("INSERT INTO food_images (inventory_id, image_name, image_path) VALUES (:iid, :name, :path)"),
                    {"iid": target_inventory_id, "name": unique_filename, "path": str(image_path)},
                )
                image_id = img_res.lastrowid
                pred_res = conn.execute(
                    text("""
                        INSERT INTO predictions
                        (image_id, food_category, freshness_status, confidence, rotten_regions,
                         rotten_area_percent, rotten_output_path, rotten_mask_path)
                        VALUES (:img_id, :cat, :status, :conf, :reg, :pct, :out_p, :mask_p)
                    """),
                    {
                        "img_id": image_id,
                        "cat": food_category,
                        "status": freshness_status,
                        "conf": confidence,
                        "reg": rotten_regions,
                        "pct": rotten_area_percent,
                        "out_p": rotten_output_path,
                        "mask_p": rotten_mask_path,
                    },
                )
                prediction_id = pred_res.lastrowid
            else:
                img_res = conn.execute(
                    text("""
                        INSERT INTO food_images (inventory_id, image_name, image_path)
                        VALUES (:iid, :name, :path) RETURNING image_id
                    """),
                    {"iid": target_inventory_id, "name": unique_filename, "path": str(image_path)},
                )
                image_id = img_res.scalar_one()
                pred_res = conn.execute(
                    text("""
                        INSERT INTO predictions
                        (image_id, food_category, freshness_status, confidence, rotten_regions,
                         rotten_area_percent, rotten_output_path, rotten_mask_path)
                        VALUES (:img_id, :cat, :status, :conf, :reg, :pct, :out_p, :mask_p)
                        RETURNING prediction_id
                    """),
                    {
                        "img_id": image_id,
                        "cat": food_category,
                        "status": freshness_status,
                        "conf": confidence,
                        "reg": rotten_regions,
                        "pct": rotten_area_percent,
                        "out_p": rotten_output_path,
                        "mask_p": rotten_mask_path,
                    },
                )
                prediction_id = pred_res.scalar_one()

        persisted = True
        rotten_output_url, rotten_mask_url = _artifact_urls_for_prediction(
            prediction_id, rotten_output_path, rotten_mask_path
        )

        return {
            "message": "Prediction completed and saved to database",
            "food_category": food_category,
            "freshness_status": freshness_status,
            "confidence": confidence,
            "freshness_score": freshness_score,
            "rotten_regions": rotten_regions,
            "rotten_area_percent": round(rotten_area_percent, 2),
            "rotten_output_url": rotten_output_url,
            "rotten_mask_url": rotten_mask_url,
            "prediction_id": prediction_id,
            "image_id": image_id,
            "inventory_id": target_inventory_id,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Prediction pipeline failed: %s", e)
        raise HTTPException(status_code=500, detail="Freshness prediction failed due to a processing error.")
    finally:
        try:
            await file.close()
        except Exception:
            pass
        if not persisted and image_path.exists():
            image_path.unlink(missing_ok=True)


@app.get("/predictions", tags=["ML Pipeline"])
def get_predictions(
    inventory_id: Optional[int] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    """List prediction history isolated by user ownership."""
    is_admin = current_user["role"] == "Administrator"
    uid = current_user["user_id"]

    try:
        with engine.begin() as conn:
            query = """
                SELECT
                    p.prediction_id,
                    p.image_id,
                    p.food_category,
                    p.freshness_status,
                    p.confidence,
                    p.rotten_regions,
                    p.rotten_area_percent,
                    p.rotten_output_path,
                    p.rotten_mask_path,
                    p.predicted_at,
                    i.inventory_id,
                    i.food_name,
                    i.batch_number
                FROM predictions p
                INNER JOIN food_images fi ON p.image_id = fi.image_id
                INNER JOIN inventory i ON fi.inventory_id = i.inventory_id
            """
            clauses = []
            params = {}
            if not is_admin:
                clauses.append("i.user_id = :uid")
                params["uid"] = uid
            if inventory_id is not None:
                clauses.append("i.inventory_id = :iid")
                params["iid"] = inventory_id
            if clauses:
                query += " WHERE " + " AND ".join(clauses)

            query += " ORDER BY p.predicted_at DESC, p.prediction_id DESC"
            rows = conn.execute(text(query), params).mappings().all()

        results = []
        for r in rows:
            item = dict(r)
            conf_ratio = normalize_confidence_ratio(item.get("confidence"))
            item["confidence"] = round(conf_ratio, 4)
            item["freshness_score"] = calculate_freshness_score(item["freshness_status"], conf_ratio)
            item["rotten_regions"] = int(item.get("rotten_regions") or 0)
            item["rotten_area_percent"] = float(item.get("rotten_area_percent") or 0.0)
            out_url, mask_url = _artifact_urls_for_prediction(
                item["prediction_id"],
                item.pop("rotten_output_path", None),
                item.pop("rotten_mask_path", None),
            )
            item["rotten_output_url"] = out_url
            item["rotten_mask_url"] = mask_url
            _format_dates(item, ("predicted_at",))
            results.append(item)

        return {"predictions": results}
    except Exception as e:
        logger.exception("Get predictions failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to retrieve prediction history.")


@app.get("/predictions/{prediction_id}", tags=["ML Pipeline"])
def get_prediction_detail(prediction_id: int, current_user: dict = Depends(get_current_user)):
    """Retrieve single prediction detail with ownership check."""
    is_admin = current_user["role"] == "Administrator"
    uid = current_user["user_id"]

    try:
        with engine.begin() as conn:
            query = """
                SELECT
                    p.prediction_id,
                    p.image_id,
                    p.food_category,
                    p.freshness_status,
                    p.confidence,
                    p.rotten_regions,
                    p.rotten_area_percent,
                    p.rotten_output_path,
                    p.rotten_mask_path,
                    p.predicted_at,
                    i.inventory_id,
                    i.food_name,
                    i.batch_number,
                    i.user_id
                FROM predictions p
                INNER JOIN food_images fi ON p.image_id = fi.image_id
                INNER JOIN inventory i ON fi.inventory_id = i.inventory_id
                WHERE p.prediction_id = :pid
            """
            params = {"pid": prediction_id}
            if not is_admin:
                query += " AND i.user_id = :uid"
                params["uid"] = uid

            row = conn.execute(text(query), params).mappings().first()
            if not row:
                raise HTTPException(status_code=404, detail="Prediction not found or you lack permission.")

        data = dict(row)
        conf_ratio = normalize_confidence_ratio(data.get("confidence"))
        data["confidence"] = round(conf_ratio, 4)
        data["freshness_score"] = calculate_freshness_score(data["freshness_status"], conf_ratio)
        data["rotten_regions"] = int(data.get("rotten_regions") or 0)
        data["rotten_area_percent"] = float(data.get("rotten_area_percent") or 0.0)
        out_url, mask_url = _artifact_urls_for_prediction(
            data["prediction_id"],
            data.pop("rotten_output_path", None),
            data.pop("rotten_mask_path", None),
        )
        data["rotten_output_url"] = out_url
        data["rotten_mask_url"] = mask_url
        return _format_dates(data, ("predicted_at",))
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Get prediction detail failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to retrieve prediction details.")


@app.get("/predictions/{prediction_id}/artifact/{kind}", tags=["ML Pipeline"])
def get_prediction_artifact(
    prediction_id: int,
    kind: str,
    current_user: dict = Depends(get_current_user),
):
    """Serve prediction output artifacts or source image strictly to authorized owner or Administrator."""
    if kind not in {"rotten", "mask", "source"}:
        raise HTTPException(status_code=400, detail="Invalid artifact type.")

    is_admin = current_user["role"] == "Administrator"
    uid = current_user["user_id"]

    with engine.begin() as conn:
        query = """
            SELECT
                p.rotten_output_path,
                p.rotten_mask_path,
                fi.image_path
            FROM predictions p
            INNER JOIN food_images fi ON p.image_id = fi.image_id
            INNER JOIN inventory i ON fi.inventory_id = i.inventory_id
            WHERE p.prediction_id = :pid
        """
        params = {"pid": prediction_id}
        if not is_admin:
            query += " AND i.user_id = :uid"
            params["uid"] = uid

        row = conn.execute(text(query), params).mappings().first()
        if not row:
            raise HTTPException(status_code=404, detail="Prediction artifact not found or access denied.")

    if kind == "rotten":
        target = _resolve_safe_path(ML_OUTPUT_FOLDER, row["rotten_output_path"])
    elif kind == "mask":
        target = _resolve_safe_path(ML_OUTPUT_FOLDER, row["rotten_mask_path"])
    else:
        target = _resolve_safe_path(UPLOAD_FOLDER, row["image_path"])

    if not target or not target.is_file():
        raise HTTPException(status_code=404, detail="Artifact file is not available on disk.")

    return FileResponse(path=str(target))


@app.get("/ml-output/{subpath:path}", tags=["ML Pipeline"])
def get_ml_output_authenticated(
    subpath: str,
    current_user: dict = Depends(get_current_user),
):
    """Authenticated access to ML output artifacts with path traversal and ownership verification."""
    candidate = (ML_OUTPUT_FOLDER / subpath).resolve()
    if not candidate.is_relative_to(ML_OUTPUT_FOLDER) or not candidate.is_file():
        raise HTTPException(status_code=404, detail="ML output file not found.")

    if current_user["role"] != "Administrator":
        with engine.begin() as conn:
            owned = conn.execute(
                text("""
                    SELECT 1
                    FROM predictions p
                    INNER JOIN food_images fi ON p.image_id = fi.image_id
                    INNER JOIN inventory i ON fi.inventory_id = i.inventory_id
                    WHERE i.user_id = :uid
                      AND (p.rotten_output_path = :p OR p.rotten_mask_path = :p)
                    LIMIT 1
                """),
                {"uid": current_user["user_id"], "p": str(candidate)},
            ).scalar()
            if not owned:
                raise HTTPException(status_code=403, detail="Access denied for this ML output artifact.")

    return FileResponse(path=str(candidate))


# ==========================================================
# Shelf-Life Forecast API (Transparent Heuristic Reporting)
# ==========================================================

@app.post("/predict/shelf-life", tags=["Shelf Life"])
def predict_shelf_life_endpoint(
    data: ShelfLifeInput,
    current_user: dict = Depends(get_current_user),
):
    """Predict remaining shelf life and clearly disclose heuristic vs trained model."""
    try:
        input_data = data.model_dump()
        result = predict_shelf_life(input_data)
        is_heuristic = result.get("is_heuristic", True)

        return {
            "message": "Shelf-life prediction completed",
            "food_type": data.Food_Type,
            "variety": data.Variety,
            "remaining_shelf_life_days": result["remaining_shelf_life_days"],
            "prediction_method": result.get("prediction_method", "Domain-Science Heuristic"),
            "is_heuristic": is_heuristic,
            "limitations": (
                "No trained shelf-life regression model (shelf_life_model.joblib) is present; "
                "this estimate uses a deterministic domain-science heuristic based on food category, "
                "temperature, freshness, spoilage, and rot/mold indicators."
                if is_heuristic
                else "Computed using trained shelf-life regression model."
            ),
        }
    except Exception as e:
        logger.exception("Shelf-life prediction failed: %s", e)
        raise HTTPException(status_code=500, detail="Shelf-life prediction failed.")


# ==========================================================
# Dashboard, Analytics, Alerts, Reports, Storage & Settings
# ==========================================================

@app.get("/dashboard/summary", tags=["Dashboard & Analytics"])
def dashboard_summary(current_user: dict = Depends(get_current_user)):
    """Calculate summary metrics isolated by user ownership."""
    is_admin = current_user["role"] == "Administrator"
    uid = current_user["user_id"]

    try:
        with engine.begin() as conn:
            query = """
                SELECT
                    i.inventory_id,
                    COALESCE(lp.freshness_status, 'Not Scanned') AS freshness_status,
                    COALESCE(lp.confidence, 0) AS confidence,
                    i.expiry_date
                FROM inventory i
                LEFT JOIN (
                    SELECT
                        fi.inventory_id,
                        p.freshness_status,
                        p.confidence,
                        ROW_NUMBER() OVER (
                            PARTITION BY fi.inventory_id
                            ORDER BY p.prediction_id DESC
                        ) AS rn
                    FROM food_images fi
                    INNER JOIN predictions p ON p.image_id = fi.image_id
                ) lp ON lp.inventory_id = i.inventory_id AND lp.rn = 1
            """
            params = {}
            if not is_admin:
                query += " WHERE i.user_id = :uid"
                params["uid"] = uid

            query += " ORDER BY i.inventory_id"
            rows = conn.execute(text(query), params).mappings().all()

        total_items = len(rows)
        fresh_items = good_items = acceptable_items = near_spoilage_items = spoiled_items = unscanned_items = 0
        freshness_values = []
        shelf_days_list = []
        today = datetime.now().date()

        for row in rows:
            st = (row["freshness_status"] or "Not Scanned").strip()
            conf_ratio = normalize_confidence_ratio(row["confidence"])

            if st == "Fresh":
                fresh_items += 1
            elif st == "Good":
                good_items += 1
            elif st == "Acceptable":
                acceptable_items += 1
            elif st == "Near Spoilage":
                near_spoilage_items += 1
            elif st == "Spoiled":
                spoiled_items += 1
            else:
                unscanned_items += 1

            score = calculate_freshness_score(st, conf_ratio)
            if score is not None:
                freshness_values.append(score)

            exp = row.get("expiry_date")
            if exp:
                try:
                    exp_d = datetime.strptime(exp, "%Y-%m-%d").date() if isinstance(exp, str) else exp
                    shelf_days_list.append((exp_d - today).days)
                except Exception:
                    pass

        avg_freshness = round(sum(freshness_values) / len(freshness_values), 2) if freshness_values else 0.0
        avg_shelf_life = round(sum(shelf_days_list) / len(shelf_days_list), 1) if shelf_days_list else 0.0

        return {
            "total_items": total_items,
            "fresh_items": fresh_items,
            "good_items": good_items,
            "acceptable_items": acceptable_items,
            "near_spoilage_items": near_spoilage_items,
            "spoiled_items": spoiled_items,
            "unscanned_items": unscanned_items,
            "average_freshness": avg_freshness,
            "average_shelf_life": avg_shelf_life,
            "quality_distribution": {
                "Fresh": fresh_items,
                "Good": good_items,
                "Acceptable": acceptable_items,
                "Near Spoilage": near_spoilage_items,
                "Spoiled": spoiled_items,
                "Not Scanned": unscanned_items,
            },
        }
    except Exception as e:
        logger.exception("Dashboard summary failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to compute dashboard summary.")


@app.get("/dashboard/analytics", tags=["Dashboard & Analytics"])
def dashboard_analytics(
    current_user: dict = Depends(require_roles("Retail Manager", "Food Quality Inspector", "Administrator")),
):
    """Retrieve quality, spoilage, and compliance analytics isolated by user ownership."""
    is_admin = current_user["role"] == "Administrator"
    uid = current_user["user_id"]

    try:
        with engine.begin() as conn:
            where_user = "" if is_admin else "WHERE fi.inventory_id IN (SELECT inventory_id FROM inventory WHERE user_id = :uid)"
            where_inv_user = "" if is_admin else "WHERE i.user_id = :uid"
            params = {} if is_admin else {"uid": uid}

            trend_sql = f"""
                SELECT
                    DATE(p.predicted_at) AS prediction_date,
                    AVG(
                        CASE
                            WHEN p.freshness_status IN ('Fresh', 'Good', 'Acceptable') THEN
                                (CASE WHEN p.confidence <= 1.0 THEN p.confidence * 100 ELSE p.confidence END)
                            WHEN p.freshness_status IN ('Spoiled', 'Near Spoilage') THEN
                                100 - (CASE WHEN p.confidence <= 1.0 THEN p.confidence * 100 ELSE p.confidence END)
                            ELSE NULL
                        END
                    ) AS score,
                    COUNT(*) AS scan_count,
                    SUM(CASE WHEN p.freshness_status = 'Spoiled' THEN 1 ELSE 0 END) AS spoiled_count
                FROM predictions p
                INNER JOIN food_images fi ON p.image_id = fi.image_id
                {where_user}
                GROUP BY DATE(p.predicted_at)
                ORDER BY prediction_date
            """
            trend_rows = conn.execute(text(trend_sql), params).mappings().all()

            quality_sql = f"""
                SELECT p.freshness_status AS status, COUNT(*) AS item_count
                FROM predictions p
                INNER JOIN food_images fi ON p.image_id = fi.image_id
                {where_user}
                GROUP BY p.freshness_status
                ORDER BY p.freshness_status
            """
            quality_rows = conn.execute(text(quality_sql), params).mappings().all()

            category_sql = f"""
                SELECT
                    i.category,
                    COUNT(*) AS total_items,
                    SUM(CASE WHEN p.freshness_status IN ('Near Spoilage', 'Spoiled') THEN 1 ELSE 0 END) AS risky_items
                FROM inventory i
                INNER JOIN food_images fi ON i.inventory_id = fi.inventory_id
                INNER JOIN predictions p ON fi.image_id = p.image_id
                {where_inv_user}
                GROUP BY i.category
                ORDER BY i.category
            """
            category_rows = conn.execute(text(category_sql), params).mappings().all()

            shelf_where = (
                "WHERE i.expiry_date IS NOT NULL"
                if is_admin
                else "WHERE i.user_id = :uid AND i.expiry_date IS NOT NULL"
            )
            shelf_sql = f"""
                SELECT shelf_range, COUNT(*) AS item_count
                FROM (
                    SELECT
                        CASE
                            WHEN (i.expiry_date - CURRENT_DATE) <= 2 THEN '0-2 Days'
                            WHEN (i.expiry_date - CURRENT_DATE) <= 5 THEN '3-5 Days'
                            WHEN (i.expiry_date - CURRENT_DATE) <= 10 THEN '6-10 Days'
                            ELSE '11+ Days'
                        END AS shelf_range,
                        CASE
                            WHEN (i.expiry_date - CURRENT_DATE) <= 2 THEN 1
                            WHEN (i.expiry_date - CURRENT_DATE) <= 5 THEN 2
                            WHEN (i.expiry_date - CURRENT_DATE) <= 10 THEN 3
                            ELSE 4
                        END AS sort_order
                    FROM inventory i
                    {shelf_where}
                ) shelf_data
                GROUP BY shelf_range, sort_order
                ORDER BY sort_order
            """ if not is_sqlite else f"""
                SELECT
                    CASE
                        WHEN (julianday(i.expiry_date) - julianday('now')) <= 2 THEN '0-2 Days'
                        WHEN (julianday(i.expiry_date) - julianday('now')) <= 5 THEN '3-5 Days'
                        WHEN (julianday(i.expiry_date) - julianday('now')) <= 10 THEN '6-10 Days'
                        ELSE '11+ Days'
                    END AS shelf_range,
                    COUNT(*) AS item_count
                FROM inventory i
                {shelf_where}
                GROUP BY shelf_range
            """
            shelf_rows = conn.execute(text(shelf_sql), params).mappings().all()

            zone_rows = conn.execute(text("SELECT * FROM storage_zones ORDER BY zone_name")).mappings().all()

        zones = [_compute_zone_status(dict(z)) for z in zone_rows]
        avg_compliance = round(sum(z["compliance_score"] for z in zones) / len(zones), 1) if zones else 100.0

        freshness_trend = [
            {
                "date": str(row["prediction_date"]),
                "score": round(float(row["score"] or 0), 2),
                "spoilage_rate": round((int(row["spoiled_count"] or 0) / max(1, int(row["scan_count"] or 1))) * 100, 1),
            }
            for row in trend_rows
        ]
        quality_distribution = [
            {"status": row["status"], "count": int(row["item_count"])}
            for row in quality_rows
        ]
        spoilage_risk = []
        for row in category_rows:
            total = int(row["total_items"] or 0)
            risky = int(row["risky_items"] or 0)
            risk = round((risky / total) * 100, 2) if total > 0 else 0.0
            spoilage_risk.append({"category": row["category"], "risk": risk, "good_rate": round(100.0 - risk, 2)})

        shelf_life_distribution = [
            {"range": row["shelf_range"], "count": int(row["item_count"])}
            for row in shelf_rows
        ]

        return {
            "freshness_trend": freshness_trend,
            "quality_distribution": quality_distribution,
            "spoilage_risk": spoilage_risk,
            "shelf_life_distribution": shelf_life_distribution,
            "storage_zones": zones,
            "compliance_index": avg_compliance,
        }
    except Exception as e:
        logger.exception("Dashboard analytics failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to compute analytics.")


@app.get("/dashboard/alerts", tags=["Dashboard & Analytics"])
def dashboard_alerts(current_user: dict = Depends(get_current_user)):
    """Generate freshness and expiry alerts isolated by user ownership with persistent read/dismiss state."""
    is_admin = current_user["role"] == "Administrator"
    uid = current_user["user_id"]

    try:
        with engine.begin() as conn:
            pred_query = """
                SELECT
                    p.prediction_id,
                    i.food_name,
                    i.batch_number,
                    p.freshness_status,
                    p.confidence,
                    p.rotten_area_percent,
                    p.predicted_at
                FROM predictions p
                INNER JOIN food_images fi ON p.image_id = fi.image_id
                INNER JOIN inventory i ON fi.inventory_id = i.inventory_id
            """
            params = {}
            if not is_admin:
                pred_query += " WHERE i.user_id = :uid"
                params["uid"] = uid
            pred_query += " ORDER BY p.predicted_at DESC, p.prediction_id DESC LIMIT 50"
            pred_rows = conn.execute(text(pred_query), params).mappings().all()

            inv_query = """
                SELECT inventory_id, food_name, batch_number, expiry_date
                FROM inventory
                WHERE expiry_date IS NOT NULL
            """
            if not is_admin:
                inv_query += " AND user_id = :uid"
            inv_rows = conn.execute(text(inv_query), params).mappings().all()

            state_rows = conn.execute(
                text("SELECT alert_key, is_read, is_dismissed FROM user_alert_states WHERE user_id = :uid"),
                {"uid": uid},
            ).mappings().all()

        state_map = {r["alert_key"]: {"read": bool(r["is_read"]), "dismissed": bool(r["is_dismissed"])} for r in state_rows}
        alerts = []
        today = datetime.now().date()

        for row in pred_rows:
            alert_key = f"prediction_{row['prediction_id']}"
            st = state_map.get(alert_key, {})
            if st.get("dismissed"):
                continue

            status_val = row["freshness_status"] or "Unknown"
            conf_pct = normalize_confidence_ratio(row["confidence"]) * 100.0
            rotten_pct = float(row.get("rotten_area_percent") or 0.0)

            if status_val == "Spoiled":
                level = "Critical"
                title = "Food item classified as spoiled"
            elif status_val in ("Near Spoilage", "Warning"):
                level = "Warning"
                title = "Food item is near spoilage"
            else:
                level = "Information"
                title = "Food prediction scan logged"

            alerts.append({
                "id": alert_key,
                "type": "Freshness Alert",
                "level": level,
                "title": title,
                "target": f"{row['food_name']} (Batch #{row['batch_number'] or 'N/A'})",
                "details": f"AI classification: {status_val}. Confidence: {conf_pct:.1f}%. Rotten area: {rotten_pct:.1f}%.",
                "timestamp": row["predicted_at"].isoformat() if hasattr(row["predicted_at"], "isoformat") else str(row["predicted_at"]),
                "status": status_val,
                "read": st.get("read", False),
            })

        for row in inv_rows:
            exp = row["expiry_date"]
            try:
                exp_d = datetime.strptime(exp, "%Y-%m-%d").date() if isinstance(exp, str) else exp
                days_left = (exp_d - today).days
            except Exception:
                continue

            if days_left <= 3:
                alert_key = f"expiry_{row['inventory_id']}"
                st = state_map.get(alert_key, {})
                if st.get("dismissed"):
                    continue
                level = "Critical" if days_left < 0 else "Warning"
                title = "Food batch expired" if days_left < 0 else f"Expiring in {days_left} day(s)"
                alerts.append({
                    "id": alert_key,
                    "type": "Shelf-Life Warning",
                    "level": level,
                    "title": title,
                    "target": f"{row['food_name']} (Batch #{row['batch_number'] or 'N/A'})",
                    "details": f"Batch expiry date is {exp_d.isoformat()}.",
                    "timestamp": exp_d.isoformat(),
                    "status": "Expired" if days_left < 0 else "Expiring Soon",
                    "read": st.get("read", False),
                })

        return alerts
    except Exception as e:
        logger.exception("Dashboard alerts failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to load alerts.")


@app.post("/dashboard/alerts/read-all", tags=["Dashboard & Analytics"])
def mark_all_alerts_read(current_user: dict = Depends(get_current_user)):
    """Mark all visible alerts as read for the current user."""
    alerts = dashboard_alerts(current_user=current_user)
    uid = current_user["user_id"]
    try:
        with engine.begin() as conn:
            for a in alerts:
                conn.execute(
                    text("""
                        INSERT INTO user_alert_states (user_id, alert_key, is_read, is_dismissed)
                        VALUES (:uid, :ak, :rd, :dis)
                        ON CONFLICT (user_id, alert_key) DO UPDATE SET is_read = :rd
                    """),
                    {
                        "uid": uid,
                        "ak": a["id"],
                        "rd": 1 if is_sqlite else True,
                        "dis": 0 if is_sqlite else False,
                    },
                )
        return {"message": "All alerts marked as read."}
    except Exception as e:
        logger.exception("Mark all alerts read failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to update alert states.")


@app.patch("/dashboard/alerts/{alert_key}", tags=["Dashboard & Analytics"])
def update_alert_state(
    alert_key: str,
    data: AlertStateUpdateInput,
    current_user: dict = Depends(get_current_user),
):
    """Update read or dismissed state for a specific alert for the authenticated user."""
    uid = current_user["user_id"]
    if len(alert_key) > 100:
        raise HTTPException(status_code=400, detail="Invalid alert identifier.")
    try:
        with engine.begin() as conn:
            existing = conn.execute(
                text("SELECT is_read, is_dismissed FROM user_alert_states WHERE user_id = :uid AND alert_key = :ak"),
                {"uid": uid, "ak": alert_key},
            ).mappings().first()

            new_read = data.read if data.read is not None else (bool(existing["is_read"]) if existing else False)
            new_dis = data.dismissed if data.dismissed is not None else (bool(existing["is_dismissed"]) if existing else False)

            conn.execute(
                text("""
                    INSERT INTO user_alert_states (user_id, alert_key, is_read, is_dismissed)
                    VALUES (:uid, :ak, :rd, :dis)
                    ON CONFLICT (user_id, alert_key) DO UPDATE SET is_read = :rd, is_dismissed = :dis
                """),
                {
                    "uid": uid,
                    "ak": alert_key,
                    "rd": (1 if new_read else 0) if is_sqlite else new_read,
                    "dis": (1 if new_dis else 0) if is_sqlite else new_dis,
                },
            )
        return {"message": "Alert state updated", "id": alert_key, "read": new_read, "dismissed": new_dis}
    except Exception as e:
        logger.exception("Alert update failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to update alert state.")


@app.get("/reports/{report_type}", tags=["Reports"])
def generate_report(
    report_type: str,
    current_user: dict = Depends(
        require_roles("Retail Manager", "Warehouse Operator", "Food Quality Inspector", "Administrator")
    ),
):
    """Generate real database-backed operational reports isolated by user ownership."""
    allowed_reports = {"freshness", "shelf-life", "inventory", "waste", "compliance"}
    if report_type not in allowed_reports:
        raise HTTPException(status_code=400, detail="Unsupported report type.")

    items = get_inventory(current_user=current_user)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    today = datetime.now().date()

    lines = [
        "==========================================================",
        f"         FRESHGUARD {report_type.upper()} REPORT",
        f"         Generated: {now_str}",
        "==========================================================",
        "",
    ]

    if report_type == "freshness":
        lines.append("Batch ID   | Food Item                 | Freshness | Status")
        lines.append("----------------------------------------------------------")
        scored = []
        for it in items:
            sc = it["freshness_score"]
            sc_str = f"{sc}%" if sc is not None else "N/A"
            if sc is not None:
                scored.append(sc)
            lines.append(
                f"{str(it.get('batch_number') or it['inventory_id'])[:10].ljust(10)} | "
                f"{it['food_name'][:25].ljust(25)} | {sc_str.ljust(9)} | {it['freshness_status']}"
            )
        avg = round(sum(scored) / len(scored), 2) if scored else 0.0
        lines += ["", f"Total Batches: {len(items)}", f"Average Freshness Score (Scanned): {avg}%"]

    elif report_type == "shelf-life":
        lines.append("Batch ID   | Food Item                 | Days Left | Expiry Date")
        lines.append("----------------------------------------------------------------")
        high_risk = 0
        for it in items:
            exp = it.get("expiry_date")
            if exp:
                d_left = (date.fromisoformat(exp) - today).days
                if d_left <= 2:
                    high_risk += 1
                d_str = f"{d_left}d"
            else:
                d_str = "N/A"
            lines.append(
                f"{str(it.get('batch_number') or it['inventory_id'])[:10].ljust(10)} | "
                f"{it['food_name'][:25].ljust(25)} | {d_str.ljust(9)} | {exp or 'Not Set'}"
            )
        lines += ["", f"High Spoilage Risk Batches (<= 2 days): {high_risk}"]

    elif report_type == "inventory":
        cats = {}
        for it in items:
            c = it["category"]
            cats.setdefault(c, {"count": 0, "qty": 0, "scores": []})
            cats[c]["count"] += 1
            cats[c]["qty"] += int(it["quantity"])
            if it["freshness_score"] is not None:
                cats[c]["scores"].append(it["freshness_score"])
        lines.append("Category            | Batches | Total Quantity | Avg Freshness")
        lines.append("--------------------------------------------------------------")
        for c, info in sorted(cats.items()):
            avg_c = f"{round(sum(info['scores']) / len(info['scores']), 1)}%" if info["scores"] else "N/A"
            lines.append(f"{c[:19].ljust(19)} | {str(info['count']).ljust(7)} | {str(info['qty']).ljust(14)} | {avg_c}")
        lines += ["", f"Total Inventory Units: {sum(int(i['quantity']) for i in items)}"]

    elif report_type == "waste":
        spoiled = [i for i in items if i["freshness_status"] == "Spoiled"]
        near = [i for i in items if i["freshness_status"] == "Near Spoilage"]
        lines.append(f"Total Spoiled Batches: {len(spoiled)}")
        lines.append(f"Near Spoilage Batches: {len(near)}")
        lines.append("")
        for it in spoiled + near:
            lines.append(
                f"- {it['food_name']} (Batch #{it.get('batch_number') or it['inventory_id']}, "
                f"Status: {it['freshness_status']}, Expiry: {it.get('expiry_date') or 'N/A'})"
            )

    elif report_type == "compliance":
        with engine.begin() as conn:
            zone_rows = conn.execute(text("SELECT * FROM storage_zones ORDER BY zone_name")).mappings().all()
        zones = [_compute_zone_status(dict(z)) for z in zone_rows]
        lines.append("Zone Name        | Temp (C) | Humidity | Compliance | Risk")
        lines.append("-----------------------------------------------------------")
        for z in zones:
            lines.append(
                f"{z['zone_name'][:16].ljust(16)} | {str(z['current_temp']).ljust(8)} | "
                f"{str(z['current_humidity']).ljust(8)}% | {str(z['compliance_score']).ljust(9)}% | {z['risk_level']}"
            )

    return {
        "report_type": report_type,
        "generated_at": now_str,
        "item_count": len(items),
        "content": "\n".join(lines),
    }


@app.get("/storage/zones", tags=["Storage Monitoring"])
def get_storage_zones(
    current_user: dict = Depends(require_roles("Retail Manager", "Warehouse Operator", "Administrator")),
):
    """Retrieve storage zones telemetry and user-isolated batch counts."""
    is_admin = current_user["role"] == "Administrator"
    uid = current_user["user_id"]

    try:
        with engine.begin() as conn:
            zone_rows = conn.execute(text("SELECT * FROM storage_zones ORDER BY zone_name")).mappings().all()
            inv_query = "SELECT inventory_id, food_name, batch_number, storage_location FROM inventory"
            params = {}
            if not is_admin:
                inv_query += " WHERE user_id = :uid"
                params["uid"] = uid
            inv_rows = conn.execute(text(inv_query), params).mappings().all()

        zones = []
        for z in zone_rows:
            zd = _compute_zone_status(dict(z))
            zd["active_batches"] = sum(1 for r in inv_rows if r["storage_location"] == zd["zone_name"])
            zones.append(zd)
        return {"zones": zones}
    except Exception as e:
        logger.exception("Get storage zones failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to load storage zones.")


@app.get("/settings", tags=["Settings"])
def get_settings(current_user: dict = Depends(require_roles("Administrator"))):
    """Administrator-only: Retrieve platform threshold and notification settings."""
    try:
        with engine.begin() as conn:
            rows = conn.execute(text("SELECT setting_key, setting_value FROM system_settings")).fetchall()
        raw = {k: v for k, v in rows}
        return {
            "email_notifications": raw.get("email_notifications", "true") == "true",
            "freshness_alerts": raw.get("freshness_alerts", "true") == "true",
            "expiry_alerts": raw.get("expiry_alerts", "true") == "true",
            "storage_alerts": raw.get("storage_alerts", "true") == "true",
            "critical_limit_temp": float(raw.get("critical_limit_temp", "5.0")),
            "critical_limit_humidity": float(raw.get("critical_limit_humidity", "80.0")),
        }
    except Exception as e:
        logger.exception("Get settings failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to load settings.")


@app.put("/settings", tags=["Settings"])
def update_settings(
    data: SettingsUpdateInput,
    current_user: dict = Depends(require_roles("Administrator")),
):
    """Administrator-only: Update platform threshold and notification settings."""
    updates = {
        "email_notifications": "true" if data.email_notifications else "false",
        "freshness_alerts": "true" if data.freshness_alerts else "false",
        "expiry_alerts": "true" if data.expiry_alerts else "false",
        "storage_alerts": "true" if data.storage_alerts else "false",
        "critical_limit_temp": str(data.critical_limit_temp),
        "critical_limit_humidity": str(data.critical_limit_humidity),
    }
    try:
        with engine.begin() as conn:
            for k, v in updates.items():
                conn.execute(
                    text("""
                        INSERT INTO system_settings (setting_key, setting_value)
                        VALUES (:k, :v)
                        ON CONFLICT (setting_key) DO UPDATE SET setting_value = :v
                    """),
                    {"k": k, "v": v},
                )
        return {"message": "Settings updated successfully", **data.model_dump()}
    except Exception as e:
        logger.exception("Update settings failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to save settings.")
