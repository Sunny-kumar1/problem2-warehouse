-- Part A: Audit of marketing_sales_master
-- Each query demonstrates a specific schema or data defect along with its business impact.

-- ---------------------------------------------------------------------------
-- Defect 1: Repeated daily ad spend across multiple order/lead rows (fan-out inflation)
-- Business impact: Summing ad_spend directly overstates marketing spend by multiples,
-- making ROAS and CAC reports wildly inaccurate compared to finance invoices.
-- ---------------------------------------------------------------------------
WITH dedup_spend AS (
    SELECT
        COUNT(*) AS distinct_campaign_days,
        ROUND(SUM(distinct_spend)::numeric, 2) AS deduplicated_daily_spend_estimate
    FROM (
        SELECT
            LOWER(TRIM(platform)) AS plat,
            LOWER(TRIM(campaign_name)) AS camp,
            record_date,
            MAX(ad_spend) AS distinct_spend
        FROM marketing_sales_master
        WHERE ad_spend IS NOT NULL AND ad_spend >= 0
        GROUP BY 1, 2, 3
    ) d
),
raw_totals AS (
    SELECT
        COUNT(*) AS total_rows,
        ROUND(SUM(COALESCE(ad_spend, 0))::numeric, 2) AS naive_total_ad_spend
    FROM marketing_sales_master
)
SELECT
    r.total_rows,
    d.distinct_campaign_days,
    r.naive_total_ad_spend,
    d.deduplicated_daily_spend_estimate,
    ROUND(r.naive_total_ad_spend / NULLIF(d.deduplicated_daily_spend_estimate, 0), 2) AS inflation_factor
FROM raw_totals r
CROSS JOIN dedup_spend d;

-- Simpler direct comparison showing top campaign-days where ad_spend is duplicated:
SELECT
    record_date,
    TRIM(platform) AS platform,
    TRIM(campaign_name) AS campaign_name,
    COUNT(*) AS row_appearances,
    MAX(ad_spend) AS actual_daily_spend,
    ROUND(SUM(ad_spend)::numeric, 2) AS naive_summed_spend
FROM marketing_sales_master
WHERE ad_spend > 0
GROUP BY record_date, TRIM(platform), TRIM(campaign_name)
HAVING COUNT(*) > 5
ORDER BY row_appearances DESC
LIMIT 10;


-- ---------------------------------------------------------------------------
-- Defect 2: Repeated order_total across multi-item order rows
-- Business impact: Naive SUM(order_total) double- or triple-counts revenue on
-- multi-item orders, artificially inflating top-line revenue and ROAS.
-- ---------------------------------------------------------------------------
WITH naive_orders AS (
    SELECT
        COUNT(*) AS order_item_rows,
        COUNT(DISTINCT order_id) AS unique_orders,
        ROUND(SUM(COALESCE(order_total, 0))::numeric, 2) AS naive_sum_order_total
    FROM marketing_sales_master
    WHERE order_id IS NOT NULL
),
dedup_orders AS (
    SELECT ROUND(SUM(max_tot)::numeric, 2) AS distinct_order_total_sum
    FROM (
        SELECT order_id, MAX(order_total) AS max_tot
        FROM marketing_sales_master
        WHERE order_id IS NOT NULL
        GROUP BY order_id
    ) o
)
SELECT
    n.order_item_rows,
    n.unique_orders,
    n.naive_sum_order_total,
    d.distinct_order_total_sum
FROM naive_orders n
CROSS JOIN dedup_orders d;


-- ---------------------------------------------------------------------------
-- Defect 3: Numeric, percentage, and date columns stored as VARCHAR with dirty formats
-- Business impact: Aggregations like SUM(qty), SUM(clicks), or date-range filters fail
-- or silently skip rows because values contain commas, '%' signs, text, or mixed date formats.
-- ---------------------------------------------------------------------------
SELECT
    COUNT(*) FILTER (WHERE impressions IS NOT NULL AND impressions !~ '^[0-9]+$') AS bad_impressions_rows,
    COUNT(*) FILTER (WHERE clicks IS NOT NULL AND clicks !~ '^[0-9]+$') AS bad_clicks_rows,
    COUNT(*) FILTER (WHERE qty IS NOT NULL AND qty !~ '^[0-9]+$') AS bad_qty_rows,
    COUNT(*) FILTER (WHERE gst_percent IS NOT NULL AND gst_percent !~ '^[0-9]+(\.[0-9]+)?$') AS non_numeric_gst_rows,
    COUNT(*) FILTER (WHERE record_date ~ '^[0-9]{2}/[0-9]{2}/[0-9]{4}$') AS ddmmyyyy_record_dates,
    COUNT(*) FILTER (WHERE record_date ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$') AS iso_record_dates
FROM marketing_sales_master;


-- ---------------------------------------------------------------------------
-- Defect 4: Money stored as FLOAT and mixed rupees/paise units
-- Business impact: Some unit_price and order_total values are 100x too large (in paise)
-- and FLOAT introduces rounding drift, breaking GST reconciliation with finance.
-- ---------------------------------------------------------------------------
SELECT
    COUNT(*) FILTER (WHERE unit_price > 20000) AS suspected_paise_unit_price_rows,
    COUNT(*) FILTER (WHERE order_total > 100000) AS suspected_paise_order_total_rows,
    COUNT(*) FILTER (WHERE ad_spend < 0) AS negative_ad_spend_rows,
    MIN(unit_price) AS min_unit_price,
    MAX(unit_price) AS max_unit_price
FROM marketing_sales_master
WHERE order_id IS NOT NULL OR ad_spend IS NOT NULL;


-- ---------------------------------------------------------------------------
-- Defect 5: Inconsistent spellings & casing across platform, order_status, campaign_name, and state
-- Business impact: Group-by reports split the same campaign, status, or state into multiple
-- buckets (e.g. CANCELED vs CANCELLED), causing cancelled orders to leak into net revenue.
-- ---------------------------------------------------------------------------
SELECT 'platform' AS column_name, platform AS raw_value, COUNT(*) AS row_count
FROM marketing_sales_master
GROUP BY platform
UNION ALL
SELECT 'order_status', order_status, COUNT(*)
FROM marketing_sales_master
WHERE order_status IS NOT NULL
GROUP BY order_status
UNION ALL
SELECT 'customer_state', customer_state, COUNT(*)
FROM marketing_sales_master
WHERE customer_state IS NOT NULL
GROUP BY customer_state
ORDER BY column_name, row_count DESC;


-- ---------------------------------------------------------------------------
-- Defect 6: Multi-valued category_path violates 1NF; no normalization of products/categories
-- Business impact: Finance and merchandising cannot roll up revenue by top-level or
-- mid-level categories without brittle string splitting on inconsistent delimiters.
-- ---------------------------------------------------------------------------
SELECT
    COUNT(*) FILTER (WHERE category_path IS NOT NULL) AS rows_with_category,
    COUNT(DISTINCT category_path) AS distinct_raw_category_paths,
    COUNT(*) FILTER (WHERE category_path LIKE '%>%' AND category_path NOT LIKE '% > %') AS inconsistent_delimiter_spacing
FROM marketing_sales_master;


-- ---------------------------------------------------------------------------
-- Defect 7: No primary key, unique constraints, or validation checks (duplicate leads & impossible metrics)
-- Business impact: Duplicate lead_ids/phones distort conversion rates, while rows with
-- clicks > impressions or invalid phones/emails poison marketing attribution and ML features.
-- ---------------------------------------------------------------------------
SELECT
    COUNT(*) FILTER (
        WHERE impressions ~ '^[0-9]+$' AND clicks ~ '^[0-9]+$'
          AND clicks::int > impressions::int
    ) AS clicks_exceed_impressions_rows,
    COUNT(*) FILTER (
        WHERE lead_id IS NOT NULL AND (lead_phone IS NULL OR lead_phone !~ '[0-9]{10}')
    ) AS invalid_lead_phone_rows,
    (
        SELECT COUNT(*) FROM (
            SELECT lead_id FROM marketing_sales_master
            WHERE lead_id IS NOT NULL
            GROUP BY lead_id HAVING COUNT(*) > 1
        ) dl
    ) AS duplicated_lead_ids,
    (
        SELECT COUNT(*) FROM (
            SELECT order_id, product_sku FROM marketing_sales_master
            WHERE order_id IS NOT NULL AND product_sku IS NOT NULL
            GROUP BY order_id, product_sku HAVING COUNT(*) > 1
        ) doi
    ) AS duplicated_order_sku_rows
FROM marketing_sales_master;
