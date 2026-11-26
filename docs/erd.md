# Warehouse Schema & Entity Relationship Diagram (3NF)

## Entity Relationship Diagram

```mermaid
erDiagram
    CAMPAIGNS ||--o{ DAILY_AD_SPEND : "tracks daily metrics"
    CAMPAIGNS ||--o{ LEADS : "generates"
    CUSTOMERS ||--o{ LEADS : "submits (nullable if invalid phone)"
    CUSTOMERS ||--o{ ORDERS : "places"
    ORDERS ||--|{ ORDER_ITEMS : "contains"
    PRODUCTS ||--o{ ORDER_ITEMS : "sold in"
    CATEGORIES ||--o{ PRODUCTS : "classifies"
    CATEGORIES ||--o{ CATEGORIES : "parent_category_id"

    CAMPAIGNS {
        int campaign_id PK
        varchar platform "NOT NULL, CHECK (Meta|Google)"
        varchar campaign_name "NOT NULL, UNIQUE(platform, campaign_name)"
        timestamptz created_at
    }

    DAILY_AD_SPEND {
        int spend_id PK
        int campaign_id FK
        date spend_date "UNIQUE(campaign_id, spend_date)"
        numeric ad_spend "CHECK >= 0"
        int impressions "CHECK >= 0"
        int clicks "CHECK >= 0 AND <= impressions"
    }

    CUSTOMERS {
        int customer_id PK
        varchar phone "UNIQUE, CHECK 10-digit Indian mobile"
        varchar full_name
        varchar email
        varchar customer_state
        timestamptz created_at
    }

    LEADS {
        int lead_pk PK
        varchar lead_id "UNIQUE"
        int customer_id FK "Nullable if phone invalid"
        int campaign_id FK
        varchar lead_name
        varchar phone_clean
        varchar email_clean
        boolean is_phone_valid
        boolean is_email_valid
        timestamptz lead_created_at
    }

    CATEGORIES {
        int category_id PK
        varchar category_name "NOT NULL"
        int parent_category_id FK "Self-referencing"
        smallint level "CHECK 1..5"
    }

    PRODUCTS {
        int product_id PK
        varchar product_sku "UNIQUE"
        varchar product_name
        int category_id FK
        numeric catalog_unit_price "CHECK > 0"
        numeric default_gst_percent "CHECK 0..28"
    }

    ORDERS {
        varchar order_id PK
        int customer_id FK
        timestamptz order_ts
        varchar payment_mode "CHECK (UPI|Card|COD)"
        varchar order_status "CHECK (Delivered|Shipped|Processing|Cancelled|Returned)"
        numeric order_total "CHECK >= 0"
    }

    ORDER_ITEMS {
        int order_item_id PK
        varchar order_id FK
        int product_id FK "UNIQUE(order_id, product_id)"
        int qty "CHECK > 0"
        numeric unit_price "CHECK > 0"
        numeric gst_percent "CHECK 0..28"
        numeric line_total "GENERATED ALWAYS"
    }

    REJECTED_LEGACY_ROWS {
        int reject_id PK
        int legacy_row_id
        varchar reject_stage
        text reject_reason
        jsonb raw_payload
        timestamptz rejected_at
    }
```

## Normalisation Summary (1NF, 2NF, 3NF)

- **1NF (Atomic values & no repeating groups):** Split the packed `category_path` string (`'Men > Shirts > Linen'`) into individual rows in a hierarchical `categories` table, separated order line items out into `order_items`, and ensured every column stores a single atomic, typed value (`DATE`, `TIMESTAMPTZ`, `INT`, `NUMERIC`).
- **2NF (No partial key dependencies):** Separated attributes that only depend on part of the legacy mixed grain into their own tables — daily campaign metrics moved to `daily_ad_spend` (keyed by `(campaign_id, spend_date)`), product catalog attributes moved to `products` (keyed by `product_sku`), and order-level attributes moved to `orders` (keyed by `order_id`), preventing daily spend and order totals from repeating per item.
- **3NF (No transitive dependencies):** Moved non-key transitive attributes out of fact/transaction tables — `platform` and `campaign_name` live in `campaigns` rather than repeating on `daily_ad_spend` and `leads`; `customer_state`, `email`, and `full_name` live in `customers` rather than repeating on `orders`; and parent category relationships live in `categories` via `parent_category_id` rather than on `products`.

## Constraints Used

1. **PRIMARY KEY:** Enforced on all 9 tables (`campaign_id`, `spend_id`, `customer_id`, `lead_pk`, `category_id`, `product_id`, `order_id`, `order_item_id`, `reject_id`).
2. **FOREIGN KEY:** Links `daily_ad_spend -> campaigns`, `leads -> customers/campaigns`, `categories -> categories`, `products -> categories`, `orders -> customers`, and `order_items -> orders/products`.
3. **UNIQUE:** `campaigns(platform, campaign_name)`, `daily_ad_spend(campaign_id, spend_date)`, `customers(phone)`, `leads(lead_id)`, `categories(parent_category_id, category_name) NULLS NOT DISTINCT`, `products(product_sku)`, and `order_items(order_id, product_id)`.
4. **NOT NULL & CHECK:** Domain constraints on `platform`, `payment_mode`, `order_status`, non-negative `ad_spend` / `impressions`, `clicks <= impressions`, positive `qty` / `unit_price`, valid GST bounds (`0..28`), and 10-digit Indian mobile regex on `customers.phone`.
