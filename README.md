# FreshGuard — AI-Powered Food Freshness Monitoring Platform

FreshGuard is a full-stack, multi-user food freshness monitoring platform combining a FastAPI backend, PostgreSQL (with SQLite local development fallback), a 4-stage computer vision & ML pipeline, and a multi-page web dashboard.

> Note: The secondary `fresh/` workspace (`fresh/frontend/`, `fresh/backend/`, `fresh/Image Analysis & Freshness/`) and `frontend/Food Project/` are preserved separately in this repository.

---

## Technology Stack

- **Backend:** Python 3.14, FastAPI, Uvicorn, SQLAlchemy 2, Pydantic v2, Argon2 (`argon2-cffi`), PyJWT
- **Database:** PostgreSQL (`psycopg2-binary` / `psycopg`), with automatic SQLite fallback in local development only
- **AI / ML:** Ultralytics YOLOv8, SAM2, OpenCV, Pillow, NumPy, Pandas, Joblib
- **Frontend:** Vanilla HTML5, CSS3, ES6 JavaScript, Chart.js, Font Awesome

---

## Architecture Overview

- **Backend (`backend/`):**
  - `backend/app.py` — FastAPI REST API, OpenAPI docs (`/docs`), static `/frontend` hosting, security headers, CORS, RBAC, and multi-user data isolation.
  - `backend/auth.py` — Argon2id password hashing, revocable JWT sessions (`user_sessions` table), HttpOnly `access_token` cookies, double-submit `fg_csrf_token` CSRF protection, and server-side RBAC.
  - `backend/database.py` — SQLAlchemy engine setup, non-destructive schema migrations, indexes, and strict production database enforcement.
  - `backend/predictor.py` — 4-stage CV/ML pipeline orchestrator generating unique per-prediction artifacts.
  - `backend/shelf_life_service.py` — Shelf-life prediction wrapper with transparent heuristic/model reporting.
- **ML Pipeline (`ml_model/`):**
  1. **YOLOv8 Food Detection** (`ml_model/detection/detector.py`) — locates food bounding boxes (`fresh/Image Analysis & Freshness/yolov8n-seg.pt`).
  2. **SAM2 Segmentation** (`ml_model/segmentation/sam_segment.py`) — segments the food item using the detected bounding box (`ml_model/weights/sam2.1_hiera_small.pt`).
  3. **26-Class Freshness Classification** (`ml_model/classification/classifier.py`) — classifies food type and fresh/rotten state (`backend/models/best.pt`).
  4. **Rotten Spot Detection** (`ml_model/rotten_detection/rotten_detector.py`) — detects decay regions via HSV/morphology and computes `rotten_area_percent` over segmented fruit pixels.
  - **Shelf-Life Estimation (`ml_model/shelf_life/shelf_life_predictor.py`):** Uses a **deterministic domain-science heuristic** (`is_heuristic: true`, `prediction_method: "Domain-Science Heuristic"`). No trained `shelf_life_model.joblib` regression model is currently included.

### Required Model Weights (Local Only — Not Committed to Git)

Place the following weight files locally before running `/predict`:
- `backend/models/best.pt` — 26-class YOLOv8 freshness classification weights
- `ml_model/weights/sam2.1_hiera_small.pt` (or `sam2.1_s.pt`) — SAM2 segmentation checkpoint
- `fresh/Image Analysis & Freshness/yolov8n-seg.pt` (or `backend/models/yolov8n.pt`) — YOLOv8 food detection weights
- **Frontend (`frontend/`):**
  - Multi-page HTML/CSS/JS application served at `/frontend/` with session verification via `/auth/me`, role-based navigation, XSS escaping, and live API integration.

---

## Setup Instructions

### 1. Environment Configuration
Copy `.env.example` to `.env` and configure your values:
```bash
cp .env.example .env
```
Never commit `.env` or real credentials to Git.

### 2. Backend Setup
```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

### 3. Database Setup & Safe Migrations
Apply `PostgreSQL.sql` for a fresh PostgreSQL database:
```bash
psql -U postgres -d food_freshness_db -f PostgreSQL.sql
```
Existing databases are reconciled automatically and non-destructively on startup by `backend/database.py` (`init_db()`), adding missing columns/tables (`user_sessions`, `user_alert_states`, `system_settings`, `storage_zones`, `users.is_active`, `predictions` rotten columns, and widened `users.phone` `VARCHAR(25)`) without dropping tables or deleting data.

### 4. Running the Application
Start the FastAPI backend (which also serves the root frontend at `/frontend`):
```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```
- Frontend UI: `http://127.0.0.1:8000/frontend/login.html`
- Interactive OpenAPI Docs: `http://127.0.0.1:8000/docs`
- Health Check: `http://127.0.0.1:8000/health`

If serving `frontend/` via Live Server (e.g., port `5500`), ensure its exact origin is included in `CORS_ALLOWED_ORIGINS`.

---

## Authentication, Security & RBAC

- **Passwords:** Hashed with **Argon2id** (`argon2-cffi`). Plaintext passwords are never stored or returned.
- **Sessions & Cookies:** Login/registration issue a signed JWT containing a unique `jti` stored in `user_sessions`, delivered via an `HttpOnly`, `SameSite=Lax` cookie (`access_token`). Logout and password changes revoke server-side sessions immediately.
- **CSRF Protection:** Cookie-authenticated state-changing requests (`POST`, `PUT`, `DELETE`, `PATCH`) validate `Origin` / `Sec-Fetch-Site` and double-submit `fg_csrf_token` / `X-CSRF-Token`.
- **Roles (Server-Enforced):**
  - `Consumer`: Own inventory ("My Food"), freshness scan, predictions, shelf-life, dashboard summary, alerts.
  - `Retail Manager`: Own inventory, freshness scan, predictions, shelf-life, storage monitoring, reports, analytics.
  - `Warehouse Operator`: Own inventory, shelf-life, storage monitoring, reports, dashboard summary, alerts.
  - `Food Quality Inspector`: Own inventory, freshness scan, predictions, analytics, reports, dashboard summary, alerts.
  - `Administrator`: Cross-user inventory/prediction visibility, user management (`/users`), system thresholds (`/settings`).
- **Public Registration:** Always restricts self-registration to non-admin roles (`Administrator` requests default to `Consumer`).

---

## Key API Endpoints

| Area | Endpoints |
| :--- | :--- |
| Health | `GET /`, `GET /health` |
| Auth & Profile | `POST /auth/register`, `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`, `PUT /auth/me`, `POST /auth/change-password` |
| User Admin | `GET /users`, `POST /users`, `PUT /users/{id}/role`, `PATCH /users/{id}/status`, `DELETE /users/{id}` |
| Inventory | `GET /inventory`, `GET /inventory/{id}`, `POST /inventory`, `PUT /inventory/{id}`, `DELETE /inventory/{id}` |
| ML Pipeline | `POST /predict`, `GET /predictions`, `GET /predictions/{id}`, `GET /predictions/{id}/artifact/{kind}`, `POST /predict/shelf-life` |
| Dashboards & Ops | `GET /dashboard/summary`, `GET /dashboard/analytics`, `GET /dashboard/alerts`, `POST /dashboard/alerts/read-all`, `PATCH /dashboard/alerts/{alert_key}`, `GET /reports/{type}`, `GET /storage/zones`, `GET/PUT /settings` |

---

## Testing

The automated test suite uses an **isolated temporary SQLite database and temporary upload/output directories** so production PostgreSQL records are never modified:

```powershell
# Python syntax check
.\.venv\Scripts\python.exe -m py_compile backend\database.py backend\auth.py backend\predictor.py backend\shelf_life_service.py backend\app.py tests\test_freshguard.py

# Backend, Auth, RBAC, Isolation, ML & Frontend route tests
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# Frontend JavaScript syntax check
Get-ChildItem frontend\js\*.js | ForEach-Object { node --check $_.FullName }
```

---

## Development vs. Production Settings

| Setting | Development | Production (`ENVIRONMENT=production`) |
| :--- | :--- | :--- |
| `DATABASE_URL` | PostgreSQL or automatic local SQLite fallback | **Required** PostgreSQL; startup fails fast if unreachable |
| `REQUIRE_POSTGRES` | `false` (optional `true`) | Enforced (`true` behavior) |
| `JWT_SECRET_KEY` | Dev fallback allowed | **Required** >= 32-char secret; startup fails fast if missing/default |
| Cookie `Secure` flag | `false` (allows `http://127.0.0.1`) | `true` (HTTPS required) |
| `CORS_ALLOWED_ORIGINS` | Localhost dev ports | Explicit production HTTPS origins only |

---

## Security Notes

- Always set a strong random `JWT_SECRET_KEY` (>= 32 characters) and `ENVIRONMENT=production` in production deployments; startup fails fast if missing.
- Keep `.env` out of version control; use `.env.example` as a template.
- Uploaded images are validated by MIME type, file size (<= 10 MB), and PIL header/dimensions, stored with UUID filenames, and served only to the owning user or an `Administrator`.

---

## Known Limitations

- **Heuristic Shelf-Life:** Without `ml_model/weights/shelf_life_model.joblib`, shelf-life predictions are heuristic estimates, not trained ML regression predictions.
- **Storage Zone Telemetry:** `storage_zones` provides DB-backed zone targets and snapshots rather than live IoT hardware sensor streams.
- **Legacy Prediction Artifacts:** Historical pre-migration rows in `predictions` reference a shared `api_rotten.png` path; all new scans generate unique per-prediction UUID artifacts.
