-- Part B: Redesigned 3NF Marketing Warehouse Schema
-- Includes 8 core entities + rejected_legacy_rows for auditability during migration.

DROP TABLE IF EXISTS rejected_legacy_rows CASCADE;
DROP TABLE IF EXISTS order_items CASCADE;
DROP TABLE IF EXISTS orders CASCADE;
DROP TABLE IF EXISTS products CASCADE;
DROP TABLE IF EXISTS categories CASCADE;
DROP TABLE IF EXISTS leads CASCADE;
DROP TABLE IF EXISTS customers CASCADE;
DROP TABLE IF EXISTS daily_ad_spend CASCADE;
DROP TABLE IF EXISTS campaigns CASCADE;

-- 1. Campaigns (removes campaign_name & platform repetition from daily spend and leads)
CREATE TABLE campaigns (
    campaign_id   SERIAL PRIMARY KEY,
    platform      VARCHAR(20) NOT NULL CHECK (platform IN ('Meta', 'Google')),
    campaign_name VARCHAR(200) NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_campaigns_platform_name UNIQUE (platform, campaign_name)
);

-- 2. Daily ad spend (1 row per campaign per day)
CREATE TABLE daily_ad_spend (
    spend_id    SERIAL PRIMARY KEY,
    campaign_id INT NOT NULL REFERENCES campaigns(campaign_id),
    spend_date  DATE NOT NULL,
    ad_spend    NUMERIC(12, 2) NOT NULL CHECK (ad_spend >= 0),
    impressions INT NOT NULL CHECK (impressions >= 0),
    clicks      INT NOT NULL CHECK (clicks >= 0 AND clicks <= impressions),
    CONSTRAINT uq_daily_ad_spend_campaign_date UNIQUE (campaign_id, spend_date)
);

-- 3. Customers (1 row per unique 10-digit Indian mobile number)
CREATE TABLE customers (
    customer_id    SERIAL PRIMARY KEY,
    phone          VARCHAR(10) NOT NULL UNIQUE CHECK (phone ~ '^[6-9][0-9]{9}$'),
    full_name      VARCHAR(200),
    email          VARCHAR(200),
    customer_state VARCHAR(100),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 4. Leads (1 row per lead_id; keeps validity flags so ML features know phone/email quality at lead time)
CREATE TABLE leads (
    lead_pk         SERIAL PRIMARY KEY,
    lead_id         VARCHAR(50) NOT NULL UNIQUE,
    customer_id     INT REFERENCES customers(customer_id),
    campaign_id     INT NOT NULL REFERENCES campaigns(campaign_id),
    lead_name       VARCHAR(200),
    phone_clean     VARCHAR(10),
    email_clean     VARCHAR(200),
    is_phone_valid  BOOLEAN NOT NULL DEFAULT FALSE,
    is_email_valid  BOOLEAN NOT NULL DEFAULT FALSE,
    lead_created_at TIMESTAMPTZ NOT NULL
);

-- 5. Categories (self-referencing hierarchy for recursive rollups; replaces 'Men > Shirts > Linen')
CREATE TABLE categories (
    category_id        SERIAL PRIMARY KEY,
    category_name      VARCHAR(100) NOT NULL,
    parent_category_id INT REFERENCES categories(category_id),
    level              SMALLINT NOT NULL CHECK (level BETWEEN 1 AND 5),
    CONSTRAINT uq_category_parent_name UNIQUE NULLS NOT DISTINCT (parent_category_id, category_name)
);

-- 6. Products (1 row per SKU, linked to leaf category)
CREATE TABLE products (
    product_id          SERIAL PRIMARY KEY,
    product_sku         VARCHAR(50) NOT NULL UNIQUE,
    product_name        VARCHAR(255) NOT NULL,
    category_id         INT NOT NULL REFERENCES categories(category_id),
    catalog_unit_price  NUMERIC(10, 2) NOT NULL CHECK (catalog_unit_price > 0),
    default_gst_percent NUMERIC(5, 2) NOT NULL CHECK (default_gst_percent >= 0 AND default_gst_percent <= 28)
);

-- 7. Orders (order header; order_total stored in NUMERIC, customer_state lives in customers for 3NF)
CREATE TABLE orders (
    order_id     VARCHAR(50) PRIMARY KEY,
    customer_id  INT NOT NULL REFERENCES customers(customer_id),
    order_ts     TIMESTAMPTZ NOT NULL,
    payment_mode VARCHAR(20) NOT NULL CHECK (payment_mode IN ('UPI', 'Card', 'COD')),
    order_status VARCHAR(20) NOT NULL CHECK (order_status IN ('Delivered', 'Shipped', 'Processing', 'Cancelled', 'Returned')),
    order_total  NUMERIC(12, 2) NOT NULL CHECK (order_total >= 0)
);

-- 8. Order items (1 row per SKU per order; preserves GST rate at the time of sale)
CREATE TABLE order_items (
    order_item_id SERIAL PRIMARY KEY,
    order_id      VARCHAR(50) NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
    product_id    INT NOT NULL REFERENCES products(product_id),
    qty           INT NOT NULL CHECK (qty > 0),
    unit_price    NUMERIC(10, 2) NOT NULL CHECK (unit_price > 0),
    gst_percent   NUMERIC(5, 2) NOT NULL CHECK (gst_percent >= 0 AND gst_percent <= 28),
    line_total    NUMERIC(12, 2) GENERATED ALWAYS AS (ROUND(qty * unit_price * (1 + gst_percent / 100.0), 2)) STORED,
    CONSTRAINT uq_order_items_order_product UNIQUE (order_id, product_id)
);

-- 9. Reject table for legacy rows that fail cleaning/validation rules
CREATE TABLE rejected_legacy_rows (
    reject_id     SERIAL PRIMARY KEY,
    legacy_row_id INT,
    reject_stage  VARCHAR(40) NOT NULL,
    reject_reason TEXT NOT NULL,
    raw_payload   JSONB NOT NULL,
    rejected_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
