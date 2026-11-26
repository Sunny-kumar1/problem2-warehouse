# Part F: ML Lead Conversion Dataset — Data Dictionary & Leakage Notes

**Table:** `ml_lead_conversion_features`  
**Prediction Target:** *Will this lead place a non-cancelled order within 14 days of `lead_created_at`?*  
**Grain:** One row per unique `lead_id` (`8,500` total leads; `7,148` in the modeling `train + test` set).

---

## 1. Time-Based Split & Observed Class Balance

Because the warehouse covers 90 days (`2026-08-01` to `2026-10-29`), leads created in the final 14 days do not yet have a full 14-day outcome window (right-censoring). We split chronologically and exclude the censored tail from model training/evaluation:

| Split | Date Window (IST) | `yes` | `no` | Total |
|---|---|---:|---:|---:|
| `train` | `< 2026-09-25 00:00` | 3,321 | 1,792 | 5,113 |
| `test` | `2026-09-25` to `2026-10-15 23:59:59` | 1,388 | 647 | 2,035 |
| **Modeling Total (`train + test`)** | `2026-08-01` to `2026-10-15` | **4,709 (65.88%)** | **2,439 (34.12%)** | **7,148** |
| `censored_excluded` | `> 2026-10-15` (incomplete 14d window) | 1,031 | 321 | 1,352 |

---

## 2. Leakage Prevention Note

**What data leakage is:** Data leakage happens when features used at training time contain information that would not exist yet at prediction time (the instant the lead arrives), causing unrealistically high offline validation scores that collapse in production.

**Where leakage could have happened here and how it was prevented:**
1. **Customer order history (`prior_orders_count`, `prior_spend_inr`, `days_since_last_order`):** Joining `leads` to `orders` on `customer_id` without a timestamp filter would accidentally count the very order the model is trying to predict (plus orders weeks later). In `ml/build_lead_features.py`, the `LATERAL` subquery enforces `o.order_ts < l.lead_created_at`, strictly restricting features to orders completed *before* the lead arrived.
2. **Repeat-lead history (`prior_leads_count`):** Computed using a window function with `RANGE BETWEEN UNBOUNDED PRECEDING AND INTERVAL '1 microsecond' PRECEDING` so future enquiries by the same phone number never leak backward.
3. **Chronological split instead of random split:** A random train/test split lets a customer's October lead teach the model about their September behaviour. Splitting strictly by `lead_created_at < 2026-09-25` mimics real-world deployment.

---

## 3. Missing Values & Duplicate Handling

- **Missing `days_since_last_order` (`2,221` rows in `train + test`):** Left as `NULL` for leads with no prior orders instead of imputing `0` (which would falsely look like "ordered today"), paired with an explicit `has_prior_order` boolean flag.
- **Invalid phone/email (`147` invalid phones, `303` invalid emails):** Retained instead of dropped; `is_phone_valid` and `is_email_valid` are kept as features, and customer history defaults to `0` / `False` when `customer_id IS NULL`.
- **Duplicates:** Repeated occurrences of the exact same `lead_id` in `marketing_sales_master` were collapsed during 3NF migration. Multiple distinct `lead_id`s from the same `phone_clean` at different timestamps are kept as separate decision points and flagged via `is_repeat_phone_lead` and `prior_leads_count`.

---

## 4. Data Dictionary

| Column | Type | Known at Lead Time? | Description |
|---|---|---|---|
| `lead_pk` | `INT` (PK) | Yes | Surrogate primary key referencing `leads(lead_pk)` |
| `lead_id` | `VARCHAR(50)` | Yes | Business lead identifier from CRM |
| `lead_created_at` | `TIMESTAMPTZ` | Yes | Timestamp when lead was captured |
| `dataset_split` | `VARCHAR(20)` | Metadata | `'train'`, `'test'`, or `'censored_excluded'` |
| `platform` | `VARCHAR(20)` | Yes | Ad platform from UTM (`'Meta'` or `'Google'`) |
| `campaign_id` | `INT` | Yes | Campaign ID from UTM |
| `lead_hour_ist` | `SMALLINT` | Yes | Hour of day in IST (`0..23`) |
| `lead_weekday_ist` | `SMALLINT` | Yes | ISO day of week in IST (`1=Mon..7=Sun`) |
| `is_weekend_ist` | `BOOLEAN` | Yes | `TRUE` if Saturday or Sunday in IST |
| `is_phone_valid` | `BOOLEAN` | Yes | Whether captured phone cleaned to a valid 10-digit Indian mobile |
| `is_email_valid` | `BOOLEAN` | Yes | Whether captured email passed syntax validation |
| `has_prior_order` | `BOOLEAN` | Yes | `TRUE` if customer placed >= 1 non-cancelled order before `lead_created_at` |
| `prior_orders_count` | `INT` | Yes | Count of non-cancelled orders strictly before `lead_created_at` |
| `prior_spend_inr` | `NUMERIC(12,2)` | Yes | Sum of `order_total` for strictly prior orders (INR) |
| `days_since_last_order` | `NUMERIC(8,2)` | Yes | Days since most recent prior order; `NULL` if `has_prior_order = FALSE` |
| `is_repeat_phone_lead` | `BOOLEAN` | Yes | `TRUE` if same `phone_clean` submitted an earlier lead |
| `prior_leads_count` | `INT` | Yes | Count of earlier leads on the same phone strictly before `lead_created_at` |
| `ordered_within_14d` | `VARCHAR(3)` | **Target Label** | `'yes'` if customer placed a non-cancelled order within `(lead_created_at, lead_created_at + 14 days]`, else `'no'` |
