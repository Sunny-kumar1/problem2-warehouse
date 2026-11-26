-- Part E: Performance Tuning & Index Analysis
-- Two slowest analytical workloads:
--   1. Order attribution LATERAL lookup (Query 4 / Query 8) scanning leads by customer_id + lead_created_at
--   2. 14-day conversion funnel EXISTS check (Query 3) scanning orders by customer_id + order_ts

-- Drop test indexes first if measuring baseline "before" plans
DROP INDEX IF EXISTS idx_leads_customer_created_desc;
DROP INDEX IF EXISTS idx_orders_customer_ts_status;

-- ---------------------------------------------------------------------------
-- Slow Query A: Order attribution (Query 4)
-- Baseline EXPLAIN ANALYZE (run BEFORE creating idx_leads_customer_created_desc)
-- ---------------------------------------------------------------------------
EXPLAIN ANALYZE
SELECT
    o.order_id,
    o.order_ts,
    COALESCE(att.campaign_name, 'Unattributed') AS attributed_campaign
FROM orders o
LEFT JOIN LATERAL (
    SELECT ld.lead_id, c.campaign_name
    FROM leads ld
    JOIN campaigns c ON c.campaign_id = ld.campaign_id
    WHERE ld.customer_id = o.customer_id
      AND ld.lead_created_at < o.order_ts
    ORDER BY ld.lead_created_at DESC, ld.lead_pk DESC
    LIMIT 1
) att ON TRUE;

-- ---------------------------------------------------------------------------
-- Slow Query B: 14-day lead-to-order conversion funnel (Query 3)
-- Baseline EXPLAIN ANALYZE (run BEFORE creating idx_orders_customer_ts_status)
-- ---------------------------------------------------------------------------
EXPLAIN ANALYZE
SELECT
    c.campaign_name,
    COUNT(l.lead_pk) AS total_leads,
    COUNT(l.lead_pk) FILTER (
        WHERE EXISTS (
            SELECT 1
            FROM orders o
            WHERE o.customer_id = l.customer_id
              AND o.order_ts > l.lead_created_at
              AND o.order_ts <= l.lead_created_at + INTERVAL '14 days'
              AND o.order_status <> 'Cancelled'
        )
    ) AS converted_within_14d
FROM leads l
JOIN campaigns c ON c.campaign_id = l.campaign_id
GROUP BY c.campaign_name;

-- ---------------------------------------------------------------------------
-- Create targeted composite indexes (+ covering INCLUDE / partial filtering)
-- ---------------------------------------------------------------------------
CREATE INDEX idx_leads_customer_created_desc
    ON leads (customer_id, lead_created_at DESC, lead_pk DESC)
    INCLUDE (campaign_id, lead_id)
    WHERE customer_id IS NOT NULL;

CREATE INDEX idx_orders_customer_ts_status
    ON orders (customer_id, order_ts)
    INCLUDE (order_status)
    WHERE order_status <> 'Cancelled';

ANALYZE leads;
ANALYZE orders;
