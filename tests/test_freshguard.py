import io
import os
import shutil
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

# Configure isolated test database BEFORE importing backend modules
_TEST_TMPDIR = Path(tempfile.mkdtemp(prefix="freshguard_test_"))
_TEST_DB_PATH = _TEST_TMPDIR / "test_freshguard.sqlite"
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB_PATH.as_posix()}"
os.environ["ENVIRONMENT"] = "development"
os.environ["REQUIRE_POSTGRES"] = "false"
os.environ["JWT_SECRET_KEY"] = "test-only-secret-key-at-least-32-chars-long"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

import backend.app as app_module  # noqa: E402
import backend.auth as auth_module  # noqa: E402
import backend.predictor as predictor_module  # noqa: E402
from backend.database import engine  # noqa: E402

# Redirect uploads & ML outputs to isolated test temp directories
_TEST_UPLOADS = _TEST_TMPDIR / "uploads"
_TEST_OUTPUTS = _TEST_TMPDIR / "outputs"
_TEST_UPLOADS.mkdir(parents=True, exist_ok=True)
(_TEST_OUTPUTS / "rotten").mkdir(parents=True, exist_ok=True)
(_TEST_OUTPUTS / "segmented").mkdir(parents=True, exist_ok=True)

app_module.UPLOAD_FOLDER = _TEST_UPLOADS.resolve()
app_module.ML_OUTPUT_FOLDER = _TEST_OUTPUTS.resolve()
predictor_module.OUTPUT_DIR = _TEST_OUTPUTS.resolve()
predictor_module.ROTTEN_DIR = (_TEST_OUTPUTS / "rotten").resolve()
predictor_module.SEGMENTED_DIR = (_TEST_OUTPUTS / "segmented").resolve()

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def tearDownModule():
    engine.dispose()
    shutil.rmtree(_TEST_TMPDIR, ignore_errors=True)


class FreshGuardTestBase(unittest.TestCase):
    def _new_client(self) -> TestClient:
        return TestClient(app_module.app)

    def _register_and_login(self, email: str, password: str, role: str = "Consumer", name: str = "Test User"):
        c = self._new_client()
        r = c.post(
            "/auth/register",
            json={
                "full_name": name,
                "email": email,
                "password": password,
                "phone": "+1 415 555 0100",
                "role": role,
            },
        )
        return c, r

    def _create_admin_user(self, email: str, password: str):
        pwd_hash = auth_module.hash_password(password)
        with engine.begin() as conn:
            conn.execute(
                text("""
                    INSERT INTO users (full_name, email, password_hash, role, phone, is_active)
                    VALUES ('Admin User', :email, :pwd, 'Administrator', '+1 415 555 0001', 1)
                    ON CONFLICT (email) DO NOTHING
                """),
                {"email": email, "pwd": pwd_hash},
            )
        c = self._new_client()
        r = c.post("/auth/login", json={"email": email, "password": password})
        self.assertEqual(r.status_code, 200, r.text)
        return c


class TestAuthenticationAndSecurity(FreshGuardTestBase):
    def test_01_registration_login_hash_logout_and_expiration(self):
        c, r = self._register_and_login("alice.auth@example.com", "StrongPass123!", "Consumer", "Alice Auth")
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["user"]["email"], "alice.auth@example.com")
        self.assertEqual(body["user"]["role"], "Consumer")
        self.assertNotIn("password_hash", body["user"])
        self.assertNotIn("token", body)
        self.assertIn("access_token", c.cookies)

        # Verify Argon2 hash stored in DB
        with engine.begin() as conn:
            stored_hash = conn.execute(
                text("SELECT password_hash FROM users WHERE email = 'alice.auth@example.com'")
            ).scalar()
        self.assertTrue(stored_hash.startswith("$argon2"))
        self.assertNotEqual(stored_hash, "StrongPass123!")

        # Duplicate registration blocked
        dup = c.post(
            "/auth/register",
            json={
                "full_name": "Alice Dup",
                "email": "ALICE.AUTH@example.com",
                "password": "StrongPass123!",
                "role": "Consumer",
            },
        )
        self.assertEqual(dup.status_code, 400)

        # Invalid email rejected
        bad_email = self._new_client().post(
            "/auth/register",
            json={"full_name": "Bad Email", "email": "not-an-email", "password": "StrongPass123!"},
        )
        self.assertEqual(bad_email.status_code, 400)

        # /auth/me succeeds when logged in
        me = c.get("/auth/me")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["user"]["email"], "alice.auth@example.com")

        # Save raw cookie to verify server-side revocation after logout
        saved_cookie = c.cookies.get("access_token")
        logout_resp = c.post("/auth/logout")
        self.assertEqual(logout_resp.status_code, 200)
        self.assertEqual(c.get("/auth/me").status_code, 401)

        # Replay of old cookie must fail with 401
        replay_client = self._new_client()
        replay_client.cookies.set("access_token", saved_cookie)
        self.assertEqual(replay_client.get("/auth/me").status_code, 401)

        # Invalid password rejected
        bad_login = self._new_client().post(
            "/auth/login", json={"email": "alice.auth@example.com", "password": "WrongPassword!"}
        )
        self.assertEqual(bad_login.status_code, 401)

        # Unauthenticated private endpoint access rejected
        anon = self._new_client()
        self.assertEqual(anon.get("/inventory").status_code, 401)
        self.assertEqual(anon.get("/auth/me").status_code, 401)
        self.assertEqual(anon.get("/dashboard/summary").status_code, 401)

        # Session expiration check
        with engine.begin() as conn:
            uid = conn.execute(
                text("SELECT user_id FROM users WHERE email = 'alice.auth@example.com'")
            ).scalar()
        expired_token, _jti = auth_module.create_access_token(
            uid, "Consumer", "alice.auth@example.com", expires_delta=timedelta(seconds=-5)
        )
        exp_client = self._new_client()
        exp_client.cookies.set("access_token", expired_token)
        self.assertEqual(exp_client.get("/auth/me").status_code, 401)

    def test_02_change_password_invalidates_old_sessions(self):
        c1, r = self._register_and_login("pw.user@example.com", "InitialPass123!", "Consumer", "PW User")
        self.assertEqual(r.status_code, 200)

        c2 = self._new_client()
        r2 = c2.post("/auth/login", json={"email": "pw.user@example.com", "password": "InitialPass123!"})
        self.assertEqual(r2.status_code, 200)
        old_cookie_c1 = c1.cookies.get("access_token")

        # Wrong current password rejected
        bad_cp = c1.post(
            "/auth/change-password",
            json={"old_password": "WrongOldPassword", "new_password": "NewStrongPass456!"},
        )
        self.assertEqual(bad_cp.status_code, 400)

        # Valid password change
        ok_cp = c1.post(
            "/auth/change-password",
            json={"old_password": "InitialPass123!", "new_password": "NewStrongPass456!"},
        )
        self.assertEqual(ok_cp.status_code, 200)

        # Old session c2 and old cookie from c1 must both be invalidated
        self.assertEqual(c2.get("/auth/me").status_code, 401)
        stale_client = self._new_client()
        stale_client.cookies.set("access_token", old_cookie_c1)
        self.assertEqual(stale_client.get("/auth/me").status_code, 401)

        # Old password fails; new password logs in
        self.assertEqual(
            self._new_client().post("/auth/login", json={"email": "pw.user@example.com", "password": "InitialPass123!"}).status_code,
            401,
        )
        self.assertEqual(
            self._new_client().post("/auth/login", json={"email": "pw.user@example.com", "password": "NewStrongPass456!"}).status_code,
            200,
        )

    def test_03_csrf_protection_profile_update_and_user_deactivation(self):
        c, r = self._register_and_login("csrf.user@example.com", "CsrfPass123!", "Consumer", "CSRF User")
        self.assertEqual(r.status_code, 200)
        csrf_tok = r.json()["csrf_token"]
        user_id = r.json()["user"]["user_id"]
        self.assertTrue(csrf_tok)

        # Browser Origin without X-CSRF-Token blocked with 403
        no_csrf = c.post(
            "/inventory",
            json={"food_name": "Apple", "category": "Fruits", "quantity": 5},
            headers={"Origin": "http://127.0.0.1:8000"},
        )
        self.assertEqual(no_csrf.status_code, 403)

        # Disallowed Origin blocked with 403
        evil_origin = c.post(
            "/inventory",
            json={"food_name": "Apple", "category": "Fruits", "quantity": 5},
            headers={"Origin": "https://evil.example.com", "X-CSRF-Token": csrf_tok},
        )
        self.assertEqual(evil_origin.status_code, 403)

        # Valid Origin + matching X-CSRF-Token succeeds
        ok_csrf = c.post(
            "/inventory",
            json={"food_name": "Apple", "category": "Fruits", "quantity": 5},
            headers={"Origin": "http://127.0.0.1:8000", "X-CSRF-Token": csrf_tok},
        )
        self.assertEqual(ok_csrf.status_code, 201)

        # Profile update cannot escalate role
        prof = c.put(
            "/auth/me",
            json={"full_name": "Updated Name", "phone": "+1 415 555 0199", "role": "Administrator"},
            headers={"Origin": "http://127.0.0.1:8000", "X-CSRF-Token": csrf_tok},
        )
        self.assertEqual(prof.status_code, 200)
        self.assertEqual(prof.json()["user"]["full_name"], "Updated Name")
        self.assertEqual(prof.json()["user"]["role"], "Consumer")

        # Admin deactivation immediately revokes session and blocks login
        admin_c = self._create_admin_user("admin.deact@freshguard.com", "AdminStrong123!")
        deact = admin_c.patch(f"/users/{user_id}/status", json={"is_active": False})
        self.assertEqual(deact.status_code, 200)
        self.assertEqual(c.get("/auth/me").status_code, 401)
        self.assertEqual(
            self._new_client().post("/auth/login", json={"email": "csrf.user@example.com", "password": "CsrfPass123!"}).status_code,
            403,
        )


class TestRBACAndPrivilegeEscalation(FreshGuardTestBase):
    def test_04_all_five_roles_and_escalation_prevention(self):
        # Public registration as Administrator falls back to Consumer
        hacker_c, hacker_r = self._register_and_login(
            "hacker.admin@example.com", "StrongPass123!", role="Administrator", name="Hacker"
        )
        self.assertEqual(hacker_r.status_code, 200)
        self.assertEqual(hacker_r.json()["user"]["role"], "Consumer")

        mgr_c, _ = self._register_and_login("mgr@example.com", "StrongPass123!", role="Retail Manager", name="Manager")
        wh_c, _ = self._register_and_login("wh@example.com", "StrongPass123!", role="Warehouse Operator", name="Warehouse")
        insp_c, _ = self._register_and_login("insp@example.com", "StrongPass123!", role="Food Quality Inspector", name="Inspector")
        admin_c = self._create_admin_user("sysadmin@freshguard.com", "AdminStrong123!")

        # Consumer restrictions
        self.assertEqual(hacker_c.get("/users").status_code, 403)
        self.assertEqual(hacker_c.get("/settings").status_code, 403)
        self.assertEqual(hacker_c.get("/dashboard/analytics").status_code, 403)
        self.assertEqual(hacker_c.get("/reports/inventory").status_code, 403)
        self.assertEqual(hacker_c.get("/storage/zones").status_code, 403)
        self.assertEqual(hacker_c.post("/predict/shelf-life", json={"Food_Type": "Apple"}).status_code, 200)

        # Retail Manager permissions
        self.assertEqual(mgr_c.get("/dashboard/analytics").status_code, 200)
        self.assertEqual(mgr_c.get("/reports/inventory").status_code, 200)
        self.assertEqual(mgr_c.get("/storage/zones").status_code, 200)
        self.assertEqual(mgr_c.get("/users").status_code, 403)
        self.assertEqual(mgr_c.get("/settings").status_code, 403)

        # Warehouse Operator permissions
        self.assertEqual(wh_c.get("/storage/zones").status_code, 200)
        self.assertEqual(wh_c.get("/reports/inventory").status_code, 200)
        self.assertEqual(wh_c.get("/dashboard/analytics").status_code, 403)
        self.assertEqual(wh_c.get("/users").status_code, 403)

        # Food Quality Inspector permissions
        self.assertEqual(insp_c.get("/dashboard/analytics").status_code, 200)
        self.assertEqual(insp_c.get("/reports/freshness").status_code, 200)
        self.assertEqual(insp_c.get("/storage/zones").status_code, 403)
        self.assertEqual(insp_c.get("/users").status_code, 403)

        # Non-admin privilege escalation attempt
        self.assertEqual(
            hacker_c.put("/users/1/role", json={"role": "Administrator"}).status_code,
            403,
        )

        # Administrator permissions
        self.assertEqual(admin_c.get("/users").status_code, 200)
        self.assertEqual(admin_c.get("/settings").status_code, 200)
        self.assertEqual(
            admin_c.put(
                "/settings",
                json={
                    "email_notifications": True,
                    "freshness_alerts": True,
                    "expiry_alerts": True,
                    "storage_alerts": True,
                    "critical_limit_temp": 4.5,
                    "critical_limit_humidity": 78.0,
                },
            ).status_code,
            200,
        )


class TestMultiUserDataIsolationAndML(FreshGuardTestBase):
    def test_05_inventory_prediction_analytics_alerts_and_ml_pipeline(self):
        user_a, _ = self._register_and_login("usera@example.com", "StrongPass123!", role="Consumer", name="User A")
        user_b, _ = self._register_and_login("userb@example.com", "StrongPass123!", role="Retail Manager", name="User B")
        wh_user, _ = self._register_and_login("wh.ml@example.com", "StrongPass123!", role="Warehouse Operator", name="WH")
        admin_c = self._create_admin_user("admin.iso@freshguard.com", "AdminStrong123!")

        # User A creates an inventory item
        inv_resp = user_a.post(
            "/inventory",
            json={
                "food_name": "Fuji Apples",
                "category": "Fruits",
                "batch_number": "A-101",
                "quantity": 25,
                "manufacture_date": "2026-12-01",
                "expiry_date": "2026-12-04",
            },
        )
        self.assertEqual(inv_resp.status_code, 201, inv_resp.text)
        inv_id_a = inv_resp.json()["inventory"]["inventory_id"]

        # Invalid inventory dates or category rejected
        self.assertEqual(
            user_a.post(
                "/inventory",
                json={
                    "food_name": "Bad Dates",
                    "category": "Fruits",
                    "quantity": 5,
                    "manufacture_date": "2026-12-10",
                    "expiry_date": "2026-12-01",
                },
            ).status_code,
            400,
        )
        self.assertEqual(
            user_a.post("/inventory", json={"food_name": "Bad Cat", "category": "InvalidCat", "quantity": 5}).status_code,
            422,
        )

        # User B cannot see, modify, or delete User A's inventory
        b_list = user_b.get("/inventory").json()
        self.assertFalse(any(item["inventory_id"] == inv_id_a for item in b_list))
        self.assertEqual(user_b.get(f"/inventory/{inv_id_a}").status_code, 404)
        self.assertEqual(
            user_b.put(
                f"/inventory/{inv_id_a}",
                json={"food_name": "Tampered", "category": "Fruits", "quantity": 99},
            ).status_code,
            404,
        )
        self.assertEqual(user_b.delete(f"/inventory/{inv_id_a}").status_code, 404)

        sample_img = PROJECT_ROOT / "ml_model" / "test_samples" / "images_apple.jpg"
        self.assertTrue(sample_img.exists(), "Test sample apple image missing")

        # User B cannot predict against User A's inventory
        with open(sample_img, "rb") as f:
            unauth_pred = user_b.post(
                f"/predict?inventory_id={inv_id_a}",
                files={"file": ("apple.jpg", f, "image/jpeg")},
            )
        self.assertEqual(unauth_pred.status_code, 404)

        # Warehouse Operator cannot run /predict (403)
        with open(sample_img, "rb") as f:
            wh_pred = wh_user.post(
                f"/predict?inventory_id={inv_id_a}",
                files={"file": ("apple.jpg", f, "image/jpeg")},
            )
        self.assertEqual(wh_pred.status_code, 403)

        # Invalid image uploads & oversized payload rejected
        self.assertEqual(
            user_a.post(
                f"/predict?inventory_id={inv_id_a}",
                files={"file": ("bad.txt", io.BytesIO(b"hello world"), "text/plain")},
            ).status_code,
            400,
        )
        self.assertEqual(
            user_a.post(
                f"/predict?inventory_id={inv_id_a}",
                files={"file": ("fake.jpg", io.BytesIO(b"not actually jpeg bytes"), "image/jpeg")},
            ).status_code,
            400,
        )
        self.assertEqual(
            user_a.post(
                f"/predict?inventory_id={inv_id_a}",
                files={"file": ("huge.jpg", io.BytesIO(b"0" * (10 * 1024 * 1024 + 10)), "image/jpeg")},
            ).status_code,
            400,
        )

        # Missing inventory_id rejected
        with open(sample_img, "rb") as f:
            self.assertEqual(
                user_a.post("/predict", files={"file": ("apple.jpg", f, "image/jpeg")}).status_code,
                400,
            )

        # Valid ML prediction by User A on User A's inventory
        with open(sample_img, "rb") as f:
            ok_pred = user_a.post(
                f"/predict?inventory_id={inv_id_a}",
                files={"file": ("images_apple.jpg", f, "image/jpeg")},
            )
        self.assertEqual(ok_pred.status_code, 200, ok_pred.text)
        pred_data = ok_pred.json()
        self.assertEqual(pred_data["inventory_id"], inv_id_a)
        self.assertIn("food_category", pred_data)
        self.assertIn("freshness_status", pred_data)
        self.assertGreaterEqual(pred_data["rotten_area_percent"], 0.0)
        pred_id = pred_data["prediction_id"]
        self.assertIsNotNone(pred_id)

        # DB persistence check
        with engine.begin() as conn:
            cnt = conn.execute(
                text("SELECT COUNT(*) FROM predictions WHERE prediction_id = :pid"),
                {"pid": pred_id},
            ).scalar()
        self.assertEqual(cnt, 1)

        # Prediction & artifact isolation
        self.assertEqual(user_a.get(f"/predictions/{pred_id}").status_code, 200)
        self.assertEqual(user_b.get(f"/predictions/{pred_id}").status_code, 404)
        self.assertEqual(len(user_b.get("/predictions").json()["predictions"]), 0)
        if pred_data["rotten_output_url"]:
            art_path = pred_data["rotten_output_url"]
            self.assertEqual(user_a.get(art_path).status_code, 200)
            self.assertEqual(user_b.get(art_path).status_code, 404)
            self.assertEqual(self._new_client().get(art_path).status_code, 401)

        # Path traversal guard on /ml-output
        self.assertIn(user_a.get("/ml-output/../../.env").status_code, (403, 404))

        # Dashboard, analytics, alerts, and reports isolation
        self.assertEqual(user_b.get("/dashboard/summary").json()["total_items"], 0)
        self.assertEqual(len(user_b.get("/dashboard/analytics").json()["quality_distribution"]), 0)
        self.assertEqual(len(user_b.get("/dashboard/alerts").json()), 0)
        self.assertGreater(len(user_a.get("/dashboard/alerts").json()), 0)
        self.assertEqual(user_b.get("/reports/freshness").json()["item_count"], 0)

        # Alert read-all persistence for User A
        self.assertEqual(user_a.post("/dashboard/alerts/read-all").status_code, 200)
        self.assertTrue(all(a["read"] for a in user_a.get("/dashboard/alerts").json()))

        # Admin cross-user access
        self.assertEqual(admin_c.get(f"/inventory/{inv_id_a}").status_code, 200)
        self.assertEqual(admin_c.get(f"/predictions/{pred_id}").status_code, 200)

        # Shelf-life heuristic transparency
        sl = user_a.post(
            "/predict/shelf-life",
            json={"Food_Type": "Apple", "Variety": "Fuji", "Storage_Temperature_C": 4.0, "Freshness_Score": 85.0},
        )
        self.assertEqual(sl.status_code, 200)
        sl_data = sl.json()
        self.assertTrue(sl_data["is_heuristic"])
        self.assertIn("Heuristic", sl_data["prediction_method"])
        self.assertGreater(sl_data["remaining_shelf_life_days"], 0)

        # Frontend static pages served & free of hardcoded secrets or MockStore
        for page in (
            "index.html",
            "login.html",
            "register.html",
            "dashboard.html",
            "inventory.html",
            "add-food.html",
            "food-details.html",
            "freshness-analysis.html",
            "freshness-details.html",
            "shelf-life.html",
            "analytics.html",
            "reports.html",
            "alerts.html",
            "storage.html",
            "storage-details.html",
            "profile.html",
            "settings.html",
            "users.html",
        ):
            page_resp = self._new_client().get(f"/frontend/{page}")
            self.assertEqual(page_resp.status_code, 200, f"Failed serving /frontend/{page}")
            self.assertNotIn("Admin@1234", page_resp.text)
            self.assertNotIn("MockStore", page_resp.text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
