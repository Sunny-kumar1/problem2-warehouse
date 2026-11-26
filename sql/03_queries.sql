-- Part D: Eight Analytical Queries on the Redesigned 3NF Warehouse
-- Attribution rule used throughout:
--   An order belongs to the campaign of the customer's latest lead created
--   strictly before the order (lead_created_at < order_ts). Orders with no
--   prior lead are labeled 'Unattributed'.
-- Net revenue definition:
--   Sum of order_total for orders where order_status NOT IN ('Cancelled', 'Returned').


-- =============================================================================
-- Query 1: Weekly CTR (clicks / impressions) and CPC (spend / clicks) per campaign
-- Why written this way:
--   Aggregates sums per campaign-week first and uses NULLIF(..., 0) so days or
--   weeks with zero clicks or impressions never raise division-by-zero errors.
--   Using SUM(clicks)/SUM(impressions) gives weighted CTR rather than a skewed
--   average of daily ratios.
-- =============================================================================
SELECT
    DATE_TRUNC('week', d.spend_date)::date AS week_start,
    c.platform,
    c.campaign_name,
    SUM(d.ad_spend) AS total_spend,
    SUM(d.impressions) AS total_impressions,
    SUM(d.clicks) AS total_clicks,
    ROUND((SUM(d.clicks)::numeric / NULLIF(SUM(d.impressions), 0)) * 100, 2) AS ctr_percent,
    ROUND(SUM(d.ad_spend) / NULLIF(SUM(d.clicks), 0), 2) AS cpc_inr
FROM daily_ad_spend d
JOIN campaigns c ON c.campaign_id = d.campaign_id
GROUP BY 1, c.platform, c.campaign_name
ORDER BY week_start, c.platform, c.campaign_name;


-- =============================================================================
-- Query 2: Rank campaigns by net revenue within each platform
-- Why written this way:
--   Uses a LATERAL join to map each non-cancelled/non-returned order to the
--   customer's latest prior lead, then LEFT JOINs back to campaigns so campaigns
--   with zero attributed revenue still appear in the platform ranking via DENSE_RANK().
-- =============================================================================
WITH attributed_net_orders AS (
    SELECT
        l.campaign_id,
        o.order_id,
        o.order_total
    FROM orders o
    LEFT JOIN LATERAL (
        SELECT ld.campaign_id
        FROM leads ld
        WHERE ld.customer_id = o.customer_id
          AND ld.lead_created_at < o.order_ts
        ORDER BY ld.lead_created_at DESC, ld.lead_pk DESC
        LIMIT 1
    ) l ON TRUE
    WHERE o.order_status NOT IN ('Cancelled', 'Returned')
      AND l.campaign_id IS NOT NULL
),
campaign_rev AS (
    SELECT
        c.campaign_id,
        c.platform,
        c.campaign_name,
        COUNT(a.order_id) AS net_orders,
        COALESCE(SUM(a.order_total), 0.00) AS net_revenue
    FROM campaigns c
    LEFT JOIN attributed_net_orders a ON a.campaign_id = c.campaign_id
    GROUP BY c.campaign_id, c.platform, c.campaign_name
)
SELECT
    platform,
    DENSE_RANK() OVER (PARTITION BY platform ORDER BY net_revenue DESC) AS platform_rank,
    campaign_name,
    net_orders,
    net_revenue
FROM campaign_rev
ORDER BY platform, platform_rank, campaign_name;


-- =============================================================================
-- Query 3: Lead-to-order funnel per campaign (14-day conversion window)
-- Why written this way:
--   Uses EXISTS instead of a direct JOIN to orders so a customer who places two
--   orders within 14 days does not inflate the converted lead count. Excludes
--   Cancelled orders when counting conversions.
-- =============================================================================
SELECT
    c.platform,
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
    ) AS converted_within_14d,
    ROUND(
        100.0 * COUNT(l.lead_pk) FILTER (
            WHERE EXISTS (
                SELECT 1
                FROM orders o
                WHERE o.customer_id = l.customer_id
                  AND o.order_ts > l.lead_created_at
                  AND o.order_ts <= l.lead_created_at + INTERVAL '14 days'
                  AND o.order_status <> 'Cancelled'
            )
        ) / NULLIF(COUNT(l.lead_pk), 0),
        2
    ) AS conversion_rate_pct
FROM leads l
JOIN campaigns c ON c.campaign_id = l.campaign_id
GROUP BY c.platform, c.campaign_name
ORDER BY conversion_rate_pct DESC, total_leads DESC;


-- =============================================================================
-- Query 4: Order attribution query (latest prior lead, else 'Unattributed')
-- Why written this way:
--   LEFT JOIN LATERAL with ORDER BY lead_created_at DESC LIMIT 1 expresses the
--   "latest lead before order" rule directly and lets PostgreSQL use a composite
--   (customer_id, lead_created_at DESC) index efficiently without scanning all leads.
-- =============================================================================
SELECT
    o.order_id,
    o.customer_id,
    o.order_ts,
    o.order_status,
    o.order_total,
    COALESCE(att.platform, 'Unattributed') AS attributed_platform,
    COALESCE(att.campaign_name, 'Unattributed') AS attributed_campaign,
    att.lead_id AS attributed_lead_id,
    att.lead_created_at AS attributed_lead_ts
FROM orders o
LEFT JOIN LATERAL (
    SELECT
        ld.lead_id,
        ld.lead_created_at,
        c.platform,
        c.campaign_name
    FROM leads ld
    JOIN campaigns c ON c.campaign_id = ld.campaign_id
    WHERE ld.customer_id = o.customer_id
      AND ld.lead_created_at < o.order_ts
    ORDER BY ld.lead_created_at DESC, ld.lead_pk DESC
    LIMIT 1
) att ON TRUE
ORDER BY o.order_ts DESC, o.order_id;


-- =============================================================================
-- Query 5: Daily ad spend per platform with running total & 7-day moving average
--          (including calendar days with zero spend)
-- Why written this way:
--   Generates a complete date spine with generate_series() cross-joined with
--   platforms so zero-spend days are present as 0.00; otherwise ROWS BETWEEN 6
--   PRECEDING AND CURRENT ROW would silently span more than 7 calendar days.
-- =============================================================================
WITH date_bounds AS (
    SELECT MIN(spend_date) AS min_dt, MAX(spend_date) AS max_dt
    FROM daily_ad_spend
),
platforms AS (
    SELECT DISTINCT platform FROM campaigns
),
calendar_spine AS (
    SELECT
        gs::date AS spend_date,
        p.platform
    FROM date_bounds b
    CROSS JOIN LATERAL generate_series(b.min_dt, b.max_dt, INTERVAL '1 day') AS gs
    CROSS JOIN platforms p
),
daily_platform_spend AS (
    SELECT
        cs.spend_date,
        cs.platform,
        COALESCE(SUM(d.ad_spend), 0.00) AS daily_spend
    FROM calendar_spine cs
    LEFT JOIN campaigns c ON c.platform = cs.platform
    LEFT JOIN daily_ad_spend d ON d.campaign_id = c.campaign_id AND d.spend_date = cs.spend_date
    GROUP BY cs.spend_date, cs.platform
)
SELECT
    spend_date,
    platform,
    daily_spend,
    SUM(daily_spend) OVER (
        PARTITION BY platform
        ORDER BY spend_date
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ) AS running_total_spend,
    ROUND(
        AVG(daily_spend) OVER (
            PARTITION BY platform
            ORDER BY spend_date
            ROWS BETWEEN 6 PRECEDING AND CURRENT ROW
        ),
        2
    ) AS moving_avg_7d
FROM daily_platform_spend
ORDER BY platform, spend_date;


-- =============================================================================
-- Query 6: Find duplicate leads (same phone, different lead_id) & keep earliest
-- Why written this way:
--   Partitions valid-phone leads by phone_clean and orders chronologically.
--   Using both COUNT(*) OVER and ROW_NUMBER() OVER in one pass identifies which
--   phones had multiple lead_ids and returns only the earliest lead_id per phone.
-- =============================================================================
WITH ranked_leads AS (
    SELECT
        l.lead_pk,
        l.lead_id,
        l.phone_clean,
        l.customer_id,
        l.campaign_id,
        l.lead_created_at,
        COUNT(*) OVER (PARTITION BY l.phone_clean) AS leads_for_phone,
        ROW_NUMBER() OVER (
            PARTITION BY l.phone_clean
            ORDER BY l.lead_created_at ASC, l.lead_pk ASC
        ) AS rn
    FROM leads l
    WHERE l.phone_clean IS NOT NULL
)
SELECT
    phone_clean,
    lead_id AS earliest_lead_id,
    lead_created_at AS earliest_lead_ts,
    leads_for_phone AS total_lead_records_for_phone,
    (leads_for_phone - 1) AS duplicate_leads_collapsed
FROM ranked_leads
WHERE rn = 1
  AND leads_for_phone > 1
ORDER BY leads_for_phone DESC, phone_clean;


-- =============================================================================
-- Query 7: Net revenue rolled up through the category hierarchy (recursive CTE)
-- Why written this way:
--   Computes direct net revenue at each product's leaf category first, then uses
--   a recursive CTE (ancestor_id -> descendant_id) so every parent category
--   cleanly aggregates revenue from all its child and grandchild categories.
-- =============================================================================
WITH RECURSIVE direct_category_revenue AS (
    SELECT
        p.category_id,
        COALESCE(SUM(oi.line_total), 0.00) AS direct_net_revenue,
        COUNT(DISTINCT o.order_id) AS direct_orders
    FROM order_items oi
    JOIN orders o ON o.order_id = oi.order_id
    JOIN products p ON p.product_id = oi.product_id
    WHERE o.order_status NOT IN ('Cancelled', 'Returned')
    GROUP BY p.category_id
),
category_tree AS (
    -- Anchor: every category includes itself
    SELECT
        category_id AS ancestor_id,
        category_id AS descendant_id
    FROM categories
    UNION ALL
    -- Recursive step: walk down to children
    SELECT
        ct.ancestor_id,
        c.category_id AS descendant_id
    FROM category_tree ct
    JOIN categories c ON c.parent_category_id = ct.descendant_id
)
SELECT
    cat.level,
    cat.category_id,
    cat.category_name,
    parent_cat.category_name AS parent_category,
    ROUND(COALESCE(SUM(dcr.direct_net_revenue), 0.00), 2) AS rolled_up_net_revenue
FROM categories cat
LEFT JOIN categories parent_cat ON parent_cat.category_id = cat.parent_category_id
LEFT JOIN category_tree ct ON ct.ancestor_id = cat.category_id
LEFT JOIN direct_category_revenue dcr ON dcr.category_id = ct.descendant_id
GROUP BY cat.level, cat.category_id, cat.category_name, parent_cat.category_name
ORDER BY cat.level, rolled_up_net_revenue DESC, cat.category_name;


-- =============================================================================
-- Query 8: Monthly CAC and ROAS by campaign
--          (new customer = customer whose first-ever valid order is in that month)
-- Why written this way:
--   Finds each customer's first-ever non-cancelled/non-returned order timestamp
--   before attributing orders to campaigns, then joins monthly campaign spend
--   with monthly attributed revenue & new-customer counts via FULL OUTER JOIN
--   so months with spend but zero attributed orders still report ROAS = 0.
-- =============================================================================
WITH valid_orders AS (
    SELECT
        o.order_id,
        o.customer_id,
        o.order_ts,
        DATE_TRUNC('month', o.order_ts)::date AS order_month,
        o.order_total
    FROM orders o
    WHERE o.order_status NOT IN ('Cancelled', 'Returned')
),
customer_first_order AS (
    SELECT
        customer_id,
        DATE_TRUNC('month', MIN(order_ts))::date AS first_order_month
    FROM valid_orders
    GROUP BY customer_id
),
attributed_orders AS (
    SELECT
        vo.order_id,
        vo.customer_id,
        vo.order_month,
        vo.order_total,
        (vo.order_month = cfo.first_order_month) AS is_new_customer_month,
        l.campaign_id
    FROM valid_orders vo
    JOIN customer_first_order cfo ON cfo.customer_id = vo.customer_id
    LEFT JOIN LATERAL (
        SELECT ld.campaign_id
        FROM leads ld
        WHERE ld.customer_id = vo.customer_id
          AND ld.lead_created_at < vo.order_ts
        ORDER BY ld.lead_created_at DESC, ld.lead_pk DESC
        LIMIT 1
    ) l ON TRUE
),
monthly_rev AS (
    SELECT
        order_month AS month,
        campaign_id,
        COUNT(*) AS net_orders,
        COUNT(DISTINCT customer_id) FILTER (WHERE is_new_customer_month) AS new_customers,
        SUM(order_total) AS net_revenue
    FROM attributed_orders
    WHERE campaign_id IS NOT NULL
    GROUP BY order_month, campaign_id
),
monthly_spend AS (
    SELECT
        DATE_TRUNC('month', spend_date)::date AS month,
        campaign_id,
        SUM(ad_spend) AS ad_spend
    FROM daily_ad_spend
    GROUP BY 1, campaign_id
)
SELECT
    COALESCE(ms.month, mr.month) AS month,
    c.platform,
    c.campaign_name,
    COALESCE(ms.ad_spend, 0.00) AS ad_spend,
    COALESCE(mr.net_orders, 0) AS net_orders,
    COALESCE(mr.new_customers, 0) AS new_customers,
    COALESCE(mr.net_revenue, 0.00) AS net_revenue,
    ROUND(COALESCE(ms.ad_spend, 0.00) / NULLIF(mr.new_customers, 0), 2) AS cac_inr,
    ROUND(COALESCE(mr.net_revenue, 0.00) / NULLIF(ms.ad_spend, 0), 2) AS roas
FROM monthly_spend ms
FULL OUTER JOIN monthly_rev mr
    ON mr.month = ms.month AND mr.campaign_id = ms.campaign_id
JOIN campaigns c ON c.campaign_id = COALESCE(ms.campaign_id, mr.campaign_id)
ORDER BY month, c.platform, roas DESC NULLS LAST;
