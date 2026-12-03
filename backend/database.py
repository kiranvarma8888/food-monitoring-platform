import logging
import os
from dotenv import load_dotenv
from sqlalchemy import create_engine, event, text

load_dotenv()

logger = logging.getLogger("freshguard.database")

DATABASE_URL = os.getenv("DATABASE_URL")
ENVIRONMENT = os.getenv("ENVIRONMENT", "development").strip().lower()
REQUIRE_POSTGRES = os.getenv("REQUIRE_POSTGRES", "false").strip().lower() in ("true", "1", "yes")

engine = None
is_sqlite = False

if DATABASE_URL:
    is_sqlite_url = DATABASE_URL.strip().lower().startswith("sqlite")
    if is_sqlite_url and (ENVIRONMENT == "production" or REQUIRE_POSTGRES):
        raise RuntimeError(
            "FATAL: SQLite DATABASE_URL is prohibited when ENVIRONMENT=production or REQUIRE_POSTGRES=true."
        )
    try:
        connect_args = {"check_same_thread": False} if is_sqlite_url else {"connect_timeout": 5}
        test_engine = create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True)
        with test_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        engine = test_engine
        is_sqlite = test_engine.url.get_backend_name() == "sqlite"
        safe_url = test_engine.url.render_as_string(hide_password=True)
        db_label = "SQLite" if is_sqlite else "PostgreSQL"
        print(f"Connected to primary database ({db_label}): {safe_url}")
    except Exception as e:
        if ENVIRONMENT == "production" or REQUIRE_POSTGRES:
            raise RuntimeError(
                f"FATAL: Production database connection failed ({e}). Silent SQLite fallback is strictly prohibited."
            )
        print(f"Primary database unreachable ({e}). Falling back to local development SQLite database.")
        engine = None

if engine is None:
    if ENVIRONMENT == "production" or REQUIRE_POSTGRES:
        raise RuntimeError(
            "FATAL: DATABASE_URL is not configured or PostgreSQL is unreachable. SQLite fallback is disabled in production."
        )
    sqlite_url = "sqlite:///food_freshness_db.sqlite"
    engine = create_engine(sqlite_url, connect_args={"check_same_thread": False})
    is_sqlite = True
    print("Using local development database:", sqlite_url)

if is_sqlite:
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


DEFAULT_STORAGE_ZONES = [
    ("Cold Storage A", 2.0, 5.0, 80.0, 90.0, 3.8, 85.0, "Optimal", "None"),
    ("Cold Storage B", 2.0, 5.0, 70.0, 80.0, 4.4, 74.0, "Good", "None"),
    ("Freezer Zone A", -22.0, -15.0, 40.0, 50.0, -18.2, 45.0, "Optimal", "None"),
    ("Shelf B1", 15.0, 22.0, 55.0, 65.0, 18.2, 62.0, "High", "Medium"),
    ("Shelf C2", 12.0, 16.0, 60.0, 70.0, 14.5, 68.0, "Good", "Low"),
]

DEFAULT_SETTINGS = {
    "email_notifications": "true",
    "freshness_alerts": "true",
    "expiry_alerts": "true",
    "storage_alerts": "true",
    "critical_limit_temp": "5.0",
    "critical_limit_humidity": "80.0",
}


def _ensure_sqlite_column(conn, table_name: str, column_name: str, column_def: str):
    cols = {
        row[1]
        for row in conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()
    }
    if column_name not in cols:
        conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_def}"))


def init_db():
    """Ensure required database tables exist with non-destructive migrations, indexes, and defaults."""
    try:
        with engine.begin() as conn:
            if is_sqlite:
                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS users (
                        user_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        full_name TEXT NOT NULL,
                        email TEXT UNIQUE NOT NULL,
                        password_hash TEXT NOT NULL,
                        role TEXT NOT NULL,
                        phone TEXT,
                        is_active INTEGER NOT NULL DEFAULT 1,
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                    );
                """))
                _ensure_sqlite_column(conn, "users", "is_active", "INTEGER NOT NULL DEFAULT 1")

                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS user_sessions (
                        session_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL,
                        jti TEXT UNIQUE NOT NULL,
                        expires_at DATETIME NOT NULL,
                        revoked INTEGER NOT NULL DEFAULT 0,
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                        FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
                    );
                """))

                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS inventory (
                        inventory_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL,
                        food_name TEXT NOT NULL,
                        category TEXT NOT NULL,
                        batch_number TEXT,
                        quantity INTEGER NOT NULL,
                        manufacture_date DATE,
                        expiry_date DATE,
                        storage_location TEXT,
                        packaging_type TEXT,
                        storage_temperature REAL,
                        storage_humidity REAL,
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                        FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
                    );
                """))
                _ensure_sqlite_column(conn, "inventory", "storage_location", "TEXT")
                _ensure_sqlite_column(conn, "inventory", "packaging_type", "TEXT")
                _ensure_sqlite_column(conn, "inventory", "storage_temperature", "REAL")
                _ensure_sqlite_column(conn, "inventory", "storage_humidity", "REAL")

                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS food_images (
                        image_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        inventory_id INTEGER NOT NULL,
                        image_name TEXT NOT NULL,
                        image_path TEXT NOT NULL,
                        uploaded_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                        FOREIGN KEY (inventory_id) REFERENCES inventory(inventory_id) ON DELETE CASCADE
                    );
                """))

                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS predictions (
                        prediction_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        image_id INTEGER NOT NULL,
                        food_category TEXT NOT NULL,
                        freshness_status TEXT NOT NULL,
                        confidence REAL NOT NULL,
                        rotten_regions INTEGER DEFAULT 0,
                        rotten_area_percent REAL DEFAULT 0.0,
                        rotten_output_path TEXT,
                        rotten_mask_path TEXT,
                        predicted_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                        FOREIGN KEY (image_id) REFERENCES food_images(image_id) ON DELETE CASCADE
                    );
                """))
                _ensure_sqlite_column(conn, "predictions", "rotten_regions", "INTEGER DEFAULT 0")
                _ensure_sqlite_column(conn, "predictions", "rotten_area_percent", "REAL DEFAULT 0.0")
                _ensure_sqlite_column(conn, "predictions", "rotten_output_path", "TEXT")
                _ensure_sqlite_column(conn, "predictions", "rotten_mask_path", "TEXT")

                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS user_alert_states (
                        state_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL,
                        alert_key TEXT NOT NULL,
                        is_read INTEGER NOT NULL DEFAULT 0,
                        is_dismissed INTEGER NOT NULL DEFAULT 0,
                        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE (user_id, alert_key),
                        FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
                    );
                """))

                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS system_settings (
                        setting_key TEXT PRIMARY KEY,
                        setting_value TEXT NOT NULL,
                        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                    );
                """))

                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS storage_zones (
                        zone_name TEXT PRIMARY KEY,
                        target_temp_min REAL NOT NULL,
                        target_temp_max REAL NOT NULL,
                        target_humidity_min REAL NOT NULL,
                        target_humidity_max REAL NOT NULL,
                        current_temp REAL NOT NULL,
                        current_humidity REAL NOT NULL,
                        air_circulation TEXT NOT NULL DEFAULT 'Optimal',
                        light_exposure TEXT NOT NULL DEFAULT 'None',
                        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                    );
                """))

                conn.execute(text("CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS idx_user_sessions_jti ON user_sessions(jti);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS idx_user_sessions_user_id ON user_sessions(user_id);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS idx_inventory_user_id ON inventory(user_id);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS idx_food_images_inv_id ON food_images(inventory_id);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS idx_predictions_img_id ON predictions(image_id);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS idx_user_alert_states_user_id ON user_alert_states(user_id);"))
            else:
                # Non-destructive PostgreSQL migrations preserving all existing tables/records
                conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE;"))
                try:
                    phone_len = conn.execute(text("""
                        SELECT character_maximum_length
                        FROM information_schema.columns
                        WHERE table_schema = 'public' AND table_name = 'users' AND column_name = 'phone'
                    """)).scalar()
                    if phone_len is not None and phone_len < 25:
                        conn.execute(text("ALTER TABLE users ALTER COLUMN phone TYPE VARCHAR(25);"))
                except Exception as ex:
                    logger.warning("Phone column check warning: %s", ex)

                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS user_sessions (
                        session_id SERIAL PRIMARY KEY,
                        user_id INT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                        jti VARCHAR(64) UNIQUE NOT NULL,
                        expires_at TIMESTAMP NOT NULL,
                        revoked BOOLEAN NOT NULL DEFAULT FALSE,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    );
                """))

                conn.execute(text("ALTER TABLE inventory ADD COLUMN IF NOT EXISTS storage_location VARCHAR(80);"))
                conn.execute(text("ALTER TABLE inventory ADD COLUMN IF NOT EXISTS packaging_type VARCHAR(60);"))
                conn.execute(text("ALTER TABLE inventory ADD COLUMN IF NOT EXISTS storage_temperature NUMERIC(5,2);"))
                conn.execute(text("ALTER TABLE inventory ADD COLUMN IF NOT EXISTS storage_humidity NUMERIC(5,2);"))

                conn.execute(text("ALTER TABLE predictions ADD COLUMN IF NOT EXISTS rotten_regions INT DEFAULT 0;"))
                conn.execute(text("ALTER TABLE predictions ADD COLUMN IF NOT EXISTS rotten_area_percent NUMERIC(10,2) DEFAULT 0.0;"))
                conn.execute(text("ALTER TABLE predictions ADD COLUMN IF NOT EXISTS rotten_output_path TEXT;"))
                conn.execute(text("ALTER TABLE predictions ADD COLUMN IF NOT EXISTS rotten_mask_path TEXT;"))

                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS user_alert_states (
                        state_id SERIAL PRIMARY KEY,
                        user_id INT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                        alert_key VARCHAR(100) NOT NULL,
                        is_read BOOLEAN NOT NULL DEFAULT FALSE,
                        is_dismissed BOOLEAN NOT NULL DEFAULT FALSE,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE (user_id, alert_key)
                    );
                """))

                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS system_settings (
                        setting_key VARCHAR(64) PRIMARY KEY,
                        setting_value TEXT NOT NULL,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    );
                """))

                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS storage_zones (
                        zone_name VARCHAR(80) PRIMARY KEY,
                        target_temp_min NUMERIC(5,2) NOT NULL,
                        target_temp_max NUMERIC(5,2) NOT NULL,
                        target_humidity_min NUMERIC(5,2) NOT NULL,
                        target_humidity_max NUMERIC(5,2) NOT NULL,
                        current_temp NUMERIC(5,2) NOT NULL,
                        current_humidity NUMERIC(5,2) NOT NULL,
                        air_circulation VARCHAR(30) NOT NULL DEFAULT 'Optimal',
                        light_exposure VARCHAR(30) NOT NULL DEFAULT 'None',
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    );
                """))

                conn.execute(text("CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS idx_user_sessions_jti ON user_sessions(jti);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS idx_user_sessions_user_id ON user_sessions(user_id);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS idx_inventory_user_id ON inventory(user_id);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS idx_inventory_category ON inventory(category);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS idx_food_images_inv_id ON food_images(inventory_id);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS idx_predictions_img_id ON predictions(image_id);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS idx_predictions_predicted_at ON predictions(predicted_at);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS idx_predictions_freshness ON predictions(freshness_status);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS idx_user_alert_states_user_id ON user_alert_states(user_id);"))

            # Seed default storage zones if missing
            for zn, tmin, tmax, hmin, hmax, ct, ch, air, light in DEFAULT_STORAGE_ZONES:
                conn.execute(
                    text("""
                        INSERT INTO storage_zones (
                            zone_name, target_temp_min, target_temp_max,
                            target_humidity_min, target_humidity_max,
                            current_temp, current_humidity, air_circulation, light_exposure
                        ) VALUES (:zn, :tmin, :tmax, :hmin, :hmax, :ct, :ch, :air, :light)
                        ON CONFLICT (zone_name) DO NOTHING
                    """),
                    {
                        "zn": zn, "tmin": tmin, "tmax": tmax,
                        "hmin": hmin, "hmax": hmax, "ct": ct, "ch": ch,
                        "air": air, "light": light,
                    },
                )

            # Seed default system settings if missing
            for k, v in DEFAULT_SETTINGS.items():
                conn.execute(
                    text("""
                        INSERT INTO system_settings (setting_key, setting_value)
                        VALUES (:k, :v)
                        ON CONFLICT (setting_key) DO NOTHING
                    """),
                    {"k": k, "v": v},
                )

            # Upgrade any legacy unhashed passwords in users table safely
            try:
                from argon2 import PasswordHasher
                ph_local = PasswordHasher()
                rows = conn.execute(text("SELECT user_id, password_hash FROM users")).fetchall()
                for uid, pwd_hash in rows:
                    if pwd_hash and not pwd_hash.startswith("$argon2"):
                        new_h = ph_local.hash(pwd_hash)
                        conn.execute(
                            text("UPDATE users SET password_hash = :h WHERE user_id = :uid"),
                            {"h": new_h, "uid": uid},
                        )
                        print(f"Upgraded legacy password to Argon2 for user_id={uid}")
            except Exception as e:
                logger.warning("Password upgrade check skipped: %s", e)

    except Exception as e:
        logger.warning("Database init warning: %s", e)
        if ENVIRONMENT == "production" or REQUIRE_POSTGRES:
            raise


init_db()
