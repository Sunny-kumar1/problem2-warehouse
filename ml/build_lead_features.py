"""Part F: Build leakage-free ML-ready lead conversion feature table (1 row per lead)."""

import argparse
from pathlib import Path
import sys

sys.path.append(str(Path(__file__).resolve().parent.parent / "scripts"))
from db import get_connection  # noqa: E402

# Cut-off dates chosen from the 90-day dataset (2026-08-01 to 2026-10-29):
# - Leads up to 2026-09-24 go to 'train'
# - Leads from 2026-09-25 to 2026-10-15 go to 'test'
# - Leads after 2026-10-15 do NOT have a full 14-day observation window yet
#   (right-censored), so they are marked 'censored_excluded' and excluded from training/eval.
TRAIN_CUTOFF = "2026-09-25 00:00:00+05:30"
OBSERVATION_CUTOFF = "2026-10-15 23:59:59+05:30"

DDL_AND_LOAD_SQL = f"""
DROP TABLE IF EXISTS ml_lead_conversion_features;

CREATE TABLE ml_lead_conversion_features (
    lead_pk              INT PRIMARY KEY REFERENCES leads(lead_pk),
    lead_id              VARCHAR(50) NOT NULL UNIQUE,
    lead_created_at      TIMESTAMPTZ NOT NULL,
    dataset_split        VARCHAR(20) NOT NULL CHECK (dataset_split IN ('train', 'test', 'censored_excluded')),
    -- Features strictly known at lead_created_at:
    platform             VARCHAR(20) NOT NULL,
    campaign_id          INT NOT NULL,
    lead_hour_ist        SMALLINT NOT NULL CHECK (lead_hour_ist BETWEEN 0 AND 23),
    lead_weekday_ist     SMALLINT NOT NULL CHECK (lead_weekday_ist BETWEEN 1 AND 7),
    is_weekend_ist       BOOLEAN NOT NULL,
    is_phone_valid       BOOLEAN NOT NULL,
    is_email_valid       BOOLEAN NOT NULL,
    has_prior_order      BOOLEAN NOT NULL,
    prior_orders_count   INT NOT NULL,
    prior_spend_inr      NUMERIC(12, 2) NOT NULL,
    days_since_last_order NUMERIC(8, 2),
    is_repeat_phone_lead BOOLEAN NOT NULL,
    prior_leads_count    INT NOT NULL,
    -- Target label (future 14-day window):
    ordered_within_14d   VARCHAR(3) NOT NULL CHECK (ordered_within_14d IN ('yes', 'no'))
);

WITH prior_phone_leads AS (
    SELECT
        lead_pk,
        CASE
            WHEN phone_clean IS NULL THEN 0
            ELSE (
                COUNT(*) OVER (
                    PARTITION BY phone_clean
                    ORDER BY lead_created_at
                    RANGE BETWEEN UNBOUNDED PRECEDING AND INTERVAL '1 microsecond' PRECEDING
                )
            )::int
        END AS prior_leads_count
    FROM leads
)
INSERT INTO ml_lead_conversion_features
SELECT
    l.lead_pk,
    l.lead_id,
    l.lead_created_at,
    CASE
        WHEN l.lead_created_at < '{TRAIN_CUTOFF}'::timestamptz THEN 'train'
        WHEN l.lead_created_at <= '{OBSERVATION_CUTOFF}'::timestamptz THEN 'test'
        ELSE 'censored_excluded'
    END AS dataset_split,
    c.platform,
    l.campaign_id,
    EXTRACT(HOUR FROM (l.lead_created_at AT TIME ZONE 'Asia/Kolkata'))::smallint AS lead_hour_ist,
    EXTRACT(ISODOW FROM (l.lead_created_at AT TIME ZONE 'Asia/Kolkata'))::smallint AS lead_weekday_ist,
    (EXTRACT(ISODOW FROM (l.lead_created_at AT TIME ZONE 'Asia/Kolkata')) IN (6, 7)) AS is_weekend_ist,
    l.is_phone_valid,
    l.is_email_valid,
    (COALESCE(po.prior_orders_count, 0) > 0) AS has_prior_order,
    COALESCE(po.prior_orders_count, 0) AS prior_orders_count,
    COALESCE(po.prior_spend_inr, 0.00) AS prior_spend_inr,
    po.days_since_last_order,
    (COALESCE(pl.prior_leads_count, 0) > 0) AS is_repeat_phone_lead,
    COALESCE(pl.prior_leads_count, 0) AS prior_leads_count,
    CASE
        WHEN EXISTS (
            SELECT 1
            FROM orders o
            WHERE o.customer_id = l.customer_id
              AND o.order_ts > l.lead_created_at
              AND o.order_ts <= l.lead_created_at + INTERVAL '14 days'
              AND o.order_status <> 'Cancelled'
        ) THEN 'yes'
        ELSE 'no'
    END AS ordered_within_14d
FROM leads l
JOIN campaigns c ON c.campaign_id = l.campaign_id
LEFT JOIN prior_phone_leads pl ON pl.lead_pk = l.lead_pk
LEFT JOIN LATERAL (
    -- Strictly prior orders only (< lead_created_at) to prevent data leakage
    SELECT
        COUNT(*)::int AS prior_orders_count,
        ROUND(COALESCE(SUM(o.order_total), 0)::numeric, 2) AS prior_spend_inr,
        ROUND((EXTRACT(EPOCH FROM (l.lead_created_at - MAX(o.order_ts))) / 86400.0)::numeric, 2) AS days_since_last_order
    FROM orders o
    WHERE l.customer_id IS NOT NULL
      AND o.customer_id = l.customer_id
      AND o.order_ts < l.lead_created_at
      AND o.order_status <> 'Cancelled'
) po ON TRUE;
"""


def build_features(export_csv: bool = False):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(DDL_AND_LOAD_SQL)

            cur.execute("""
                SELECT
                    dataset_split,
                    ordered_within_14d,
                    COUNT(*) AS row_count
                FROM ml_lead_conversion_features
                GROUP BY dataset_split, ordered_within_14d
                ORDER BY dataset_split, ordered_within_14d;
            """)
            split_stats = cur.fetchall()

            cur.execute("""
                SELECT
                    COUNT(*) AS total_rows,
                    COUNT(*) FILTER (WHERE ordered_within_14d = 'yes') AS total_yes,
                    COUNT(*) FILTER (WHERE ordered_within_14d = 'no') AS total_no,
                    COUNT(*) FILTER (WHERE days_since_last_order IS NULL) AS null_days_since_last_order,
                    COUNT(*) FILTER (WHERE NOT is_phone_valid) AS invalid_phone_leads,
                    COUNT(*) FILTER (WHERE NOT is_email_valid) AS invalid_email_leads
                FROM ml_lead_conversion_features
                WHERE dataset_split IN ('train', 'test');
            """)
            overall = cur.fetchone()

        conn.commit()

        print("=== ML Feature Table Built: ml_lead_conversion_features ===")
        print("Split & Class Balance:")
        for split_name, label, cnt in split_stats:
            print(f"  {split_name:<18} | ordered_within_14d={label:<3} | {cnt:,}")

        tot, yes_c, no_c, null_days, bad_ph, bad_em = overall
        pos_pct = (yes_c / tot * 100.0) if tot else 0.0
        print("\nModeling Set (train + test, excluding right-censored window):")
        print(f"  Total modeling rows         : {tot:,}")
        print(f"  Class 'yes'                 : {yes_c:,} ({pos_pct:.2f}%)")
        print(f"  Class 'no'                  : {no_c:,} ({100.0 - pos_pct:.2f}%)")
        print(f"  NULL days_since_last_order  : {null_days:,} (first-time leads with has_prior_order=False)")
        print(f"  Invalid phone leads         : {bad_ph:,}")
        print(f"  Invalid email leads         : {bad_em:,}")

        if export_csv:
            out_path = Path(__file__).resolve().parent / "lead_features_sample.csv"
            with conn.cursor() as cur, out_path.open("w", encoding="utf-8") as f:
                cur.copy_expert(
                    "COPY (SELECT * FROM ml_lead_conversion_features WHERE dataset_split IN ('train', 'test') ORDER BY lead_created_at LIMIT 500) TO STDOUT WITH CSV HEADER",
                    f,
                )
            print(f"\nExported 500-row sample to {out_path}")
    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build ML-ready lead conversion dataset")
    parser.add_argument("--export-sample", action="store_true", help="Export 500 sample rows to CSV")
    args = parser.parse_args()
    build_features(export_csv=args.export_sample)
