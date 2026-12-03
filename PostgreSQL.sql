-- =====================================================
-- FreshGuard: Food Freshness Monitoring Platform
-- PostgreSQL Database Schema & Safe Migrations
-- =====================================================

-- 1. USERS TABLE
CREATE TABLE IF NOT EXISTS users (
    user_id SERIAL PRIMARY KEY,
    full_name VARCHAR(100) NOT NULL,
    email VARCHAR(100) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role VARCHAR(30) NOT NULL CHECK (
        role IN (
            'Consumer',
            'Retail Manager',
            'Warehouse Operator',
            'Food Quality Inspector',
            'Administrator'
        )
    ),
    phone VARCHAR(25),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Safe column reconciliation for existing users table
ALTER TABLE users ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE users ALTER COLUMN phone TYPE VARCHAR(25);

-- 2. USER SESSIONS TABLE (Server-side JWT revocation & expiration tracking)
CREATE TABLE IF NOT EXISTS user_sessions (
    session_id SERIAL PRIMARY KEY,
    user_id INT NOT NULL,
    jti VARCHAR(64) UNIQUE NOT NULL,
    expires_at TIMESTAMP NOT NULL,
    revoked BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_session_user
        FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE
);

-- 3. INVENTORY TABLE
CREATE TABLE IF NOT EXISTS inventory (
    inventory_id SERIAL PRIMARY KEY,
    user_id INT NOT NULL,
    food_name VARCHAR(100) NOT NULL,
    category VARCHAR(50) NOT NULL CHECK (
        category IN (
            'Fruits',
            'Vegetables',
            'Dairy Products',
            'Meat & Poultry',
            'Seafood',
            'Bakery Products',
            'Packaged Foods',
            'Beverages'
        )
    ),
    batch_number VARCHAR(50),
    quantity INT NOT NULL CHECK (quantity >= 0),
    manufacture_date DATE,
    expiry_date DATE,
    storage_location VARCHAR(80),
    packaging_type VARCHAR(60),
    storage_temperature NUMERIC(5,2),
    storage_humidity NUMERIC(5,2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_inventory_user
        FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE,

    CONSTRAINT chk_inventory_dates
        CHECK (
            manufacture_date IS NULL
            OR expiry_date IS NULL
            OR expiry_date >= manufacture_date
        )
);

ALTER TABLE inventory ADD COLUMN IF NOT EXISTS storage_location VARCHAR(80);
ALTER TABLE inventory ADD COLUMN IF NOT EXISTS packaging_type VARCHAR(60);
ALTER TABLE inventory ADD COLUMN IF NOT EXISTS storage_temperature NUMERIC(5,2);
ALTER TABLE inventory ADD COLUMN IF NOT EXISTS storage_humidity NUMERIC(5,2);

-- 4. FOOD IMAGES TABLE
CREATE TABLE IF NOT EXISTS food_images (
    image_id SERIAL PRIMARY KEY,
    inventory_id INT NOT NULL,
    image_name VARCHAR(255) NOT NULL,
    image_path TEXT NOT NULL,
    uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_image_inventory
        FOREIGN KEY (inventory_id)
        REFERENCES inventory(inventory_id)
        ON DELETE CASCADE
);

-- 5. PREDICTIONS TABLE
CREATE TABLE IF NOT EXISTS predictions (
    prediction_id SERIAL PRIMARY KEY,
    image_id INT NOT NULL,
    food_category VARCHAR(100) NOT NULL,
    freshness_status VARCHAR(20) NOT NULL CHECK (
        freshness_status IN (
            'Fresh',
            'Good',
            'Acceptable',
            'Near Spoilage',
            'Spoiled',
            'Unknown'
        )
    ),
    confidence NUMERIC(6,5) NOT NULL
        CHECK (confidence >= 0 AND confidence <= 100),
    rotten_regions INT DEFAULT 0,
    rotten_area_percent NUMERIC(10,2) DEFAULT 0.0,
    rotten_output_path TEXT,
    rotten_mask_path TEXT,
    predicted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_prediction_image
        FOREIGN KEY (image_id)
        REFERENCES food_images(image_id)
        ON DELETE CASCADE
);

ALTER TABLE predictions ADD COLUMN IF NOT EXISTS rotten_regions INT DEFAULT 0;
ALTER TABLE predictions ADD COLUMN IF NOT EXISTS rotten_area_percent NUMERIC(10,2) DEFAULT 0.0;
ALTER TABLE predictions ADD COLUMN IF NOT EXISTS rotten_output_path TEXT;
ALTER TABLE predictions ADD COLUMN IF NOT EXISTS rotten_mask_path TEXT;

-- 6. USER ALERT STATES TABLE
CREATE TABLE IF NOT EXISTS user_alert_states (
    state_id SERIAL PRIMARY KEY,
    user_id INT NOT NULL,
    alert_key VARCHAR(100) NOT NULL,
    is_read BOOLEAN NOT NULL DEFAULT FALSE,
    is_dismissed BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_alert_state_user
        FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE,

    CONSTRAINT uq_user_alert_key
        UNIQUE (user_id, alert_key)
);

-- 7. SYSTEM SETTINGS TABLE
CREATE TABLE IF NOT EXISTS system_settings (
    setting_key VARCHAR(64) PRIMARY KEY,
    setting_value TEXT NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 8. STORAGE ZONES TABLE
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

-- =====================================================
-- INDEXES FOR QUERY PERFORMANCE
-- =====================================================

CREATE INDEX IF NOT EXISTS idx_users_email
    ON users(email);

CREATE INDEX IF NOT EXISTS idx_user_sessions_jti
    ON user_sessions(jti);

CREATE INDEX IF NOT EXISTS idx_user_sessions_user_id
    ON user_sessions(user_id);

CREATE INDEX IF NOT EXISTS idx_inventory_user_id
    ON inventory(user_id);

CREATE INDEX IF NOT EXISTS idx_inventory_category
    ON inventory(category);

CREATE INDEX IF NOT EXISTS idx_food_images_inventory_id
    ON food_images(inventory_id);

CREATE INDEX IF NOT EXISTS idx_predictions_image_id
    ON predictions(image_id);

CREATE INDEX IF NOT EXISTS idx_predictions_predicted_at
    ON predictions(predicted_at);

CREATE INDEX IF NOT EXISTS idx_predictions_freshness
    ON predictions(freshness_status);

CREATE INDEX IF NOT EXISTS idx_user_alert_states_user_id
    ON user_alert_states(user_id);

-- =====================================================
-- END OF FRESHGUARD DATABASE SCHEMA
-- =====================================================
