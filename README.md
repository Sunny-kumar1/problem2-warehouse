# Meridian Threads — Marketing Warehouse Redesign (Problem 2)

## 1. Overview

This repository redesigns Meridian Threads' messy single-table spreadsheet dump (`marketing_sales_master`) into a normalised 3NF PostgreSQL warehouse. It audits the legacy table to prove data and schema defects, migrates and cleans ~47.6k legacy rows into 8 relational tables (sending bad records to a reject table), provides 8 analytical SQL queries (CTR/CPC, platform ranking, 14-day funnel, attribution, 7-day moving average, duplicate leads, recursive category revenue, and monthly CAC/ROAS), demonstrates index-based query speedups with `EXPLAIN ANALYZE`, and builds a leakage-free ML feature table for 14-day lead conversion prediction.

---

## 2. Architecture & Entity Relationship Diagram (3NF)

```mermaid
erDiagram
    CAMPAIGNS ||--o{ DAILY_AD_SPEND : "daily metrics"
    CAMPAIGNS ||--o{ LEADS : "generates"
    CUSTOMERS ||--o{ LEADS : "submits"
    CUSTOMERS ||--o{ ORDERS : "places"
    ORDERS ||--|{ ORDER_ITEMS : "contains"
    PRODUCTS ||--o{ ORDER_ITEMS : "sold in"
    CATEGORIES ||--o{ PRODUCTS : "classifies"
    CATEGORIES ||--o{ CATEGORIES : "parent_category_id"
```

Full column-level ERD and constraint details live in [docs/erd.md](docs/erd.md) and [sql/02_schema_3nf.sql](sql/02_schema_3nf.sql).

### Normalisation Notes
- **1NF:** Split packed `category_path` (`'Men > Shirts > Linen'`) into a hierarchical `categories` table, moved repeating item lines into `order_items`, and typed every column (`DATE`, `TIMESTAMPTZ`, `INT`, `NUMERIC`).
- **2NF:** Separated partial dependencies out of the mixed-grain legacy table—daily campaign metrics in `daily_ad_spend`, product attributes in `products`, and order headers in `orders`—so ad spend and order totals stop repeating per item row.
- **3NF:** Removed transitive dependencies—`platform` and `campaign_name` live only in `campaigns`, `customer_state` / `email` / `full_name` live in `customers` instead of `orders`, and category parent links live in `categories`.

---

## 3. Legacy Audit Findings (Part A)

Running [sql/01_audit_queries.sql](sql/01_audit_queries.sql) on the `47,643` generated rows in `marketing_sales_master` surfaced these defects:

1. **Repeated daily ad spend (`5.08x` naive inflation):** Naive `SUM(ad_spend)` = **₹227,393,087.95** vs deduplicated daily estimate **₹44,761,749.54** (and **₹10,175,046.03** after full cleaning of duplicates/corrupt rows), because daily spend was pasted onto every lead/order row.
2. **Repeated `order_total` across multi-item orders:** `43,575` item rows for `26,014` distinct `order_id`s caused naive `SUM(order_total)` (**₹509,530,297.29**) to nearly double distinct order totals (**₹255,842,509.30** before paise fix; **₹101,884,112.96** after paise normalization).
3. **Wrong data types (`VARCHAR` for numbers & dates):** `5,616` `impressions` and `4,017` `clicks` contained commas; `17` `qty` rows were non-numeric (`0`, `-1`, `two`); `21,780` `gst_percent` rows contained `%`; `record_date` mixed `DD/MM/YYYY` (`13,278`) and `YYYY-MM-DD` (`34,365`).
4. **Money stored as `FLOAT` + paise mix-up:** `652` item rows had `unit_price > 20,000` (stored in paise, max `449,900.0`) and `10` rows had negative `ad_spend`.
5. **Inconsistent spellings:** `order_status` mixed `Cancelled` / `CANCELED` / `CANCELLED` and `Returned` / `RTO`; `customer_state` mixed `MH` / `Maharashtra` / `maharashtra `; `platform` mixed `Meta` / `meta_ads`.
6. **Multi-valued `category_path`:** `43,575` rows packed 3-level paths into one string (`28` distinct raw variants, `6,465` missing spaces around `>`).
7. **No keys or validation checks:** `10` rows had `clicks > impressions`, `10,846` rows had missing/invalid phone formats, `5,390` `lead_id`s appeared on multiple rows, and `50` `(order_id, product_sku)` pairs were duplicated.

---

## 4. How to Run It

### Prerequisites
- Python 3.10+ (tested on Python 3.12.8)
- PostgreSQL running locally (tested on PostgreSQL 19, port `5433`)

### Step-by-Step Commands

1. **Clone/enter the repository and install Python dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

2. **Configure environment variables:**
   ```bash
   copy .env.example .env
   ```
   Edit `.env` and set `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, and `PGPASSWORD`.

3. **Generate ~50k messy rows into `marketing_sales_master` (Part A):**
   ```bash
   python scripts/generate_legacy_data.py
   ```
   *(Automatically creates the `meridian_warehouse` database if it does not exist.)*

4. **Migrate and clean into the 3NF schema (Parts B & C):**
   ```bash
   python scripts/migrate_to_3nf.py
   ```
   Observed migration output:
   - `47,643` legacy rows -> `24` campaigns, `2,089` daily ad spend rows, `5,590` customers, `8,500` leads, `25` categories, `20` products, `25,989` orders, `43,500` order items, and `95` rejected rows in `rejected_legacy_rows`.
   - Ad spend reconciled from naive **₹227,393,087.95** -> **₹10,175,046.03**; order totals reconciled from naive **₹509,530,297.29** -> **₹101,884,112.96**.

5. **Run Audit, `EXPLAIN ANALYZE` Before/After Indexes, and All 8 Queries (Parts A, D, E):**
   ```bash
   python scripts/run_audit_and_queries.py --part all
   ```
   Or run individual parts:
   ```bash
   python scripts/run_audit_and_queries.py --part audit
   python scripts/run_audit_and_queries.py --part explain
   python scripts/run_audit_and_queries.py --part queries
   ```

6. **Build the ML-ready lead conversion table (Part F):**
   ```bash
   python ml/build_lead_features.py --export-sample
   ```
   Creates `ml_lead_conversion_features` (`7,148` modeling rows: `4,709 yes` / `2,439 no`; `1,352` right-censored rows excluded). See [ml/data_dictionary.md](ml/data_dictionary.md).

---

## 5. How to Run Tests

```bash
pytest -v
```
Runs [tests/test_cleaning.py](tests/test_cleaning.py) covering phone normalization, platform/campaign standardization, mixed date/timestamp parsing, paise-to-rupees conversion, GST parsing, and email/state cleanup (`5 passed`).

---

## 6. Design Decisions (and Options Rejected)

- **Keeping leads with invalid phones/emails via validity flags instead of rejecting them:** Rejecting invalid-phone leads during migration would have erased `is_phone_valid = false` examples needed for the Part F ML dataset. Keeping them in `leads` with `customer_id = NULL` and boolean flags preserves data quality signals without breaking `customers` integrity.
- **`LEFT JOIN LATERAL` + partial covering index instead of pre-materialising an attribution column on `orders`:** Storing `attributed_campaign_id` directly on `orders` breaks if historical leads arrive late or attribution rules change. A `LATERAL` join backed by `idx_leads_customer_created_desc` computes attribution dynamically in ~61 ms across 26k orders.
- **`NUMERIC(12,2)` and `GENERATED ALWAYS AS` `line_total` instead of `FLOAT`:** Avoids binary floating-point drift on GST calculations and keeps `order_items` totals consistent with `qty`, `unit_price`, and `gst_percent`.
- **Excluding right-censored leads from ML `train`/`test`:** Leads created in the last 14 days of the dataset cannot fairly be labeled `'no'` because their 14-day window hasn't finished. We flag them as `'censored_excluded'` rather than contaminating the negative class.

---

## 7. Assumptions

- **Attribution rule:** An order belongs to the campaign of the customer's latest lead with `lead_created_at < order_ts`; orders with no prior lead are `'Unattributed'`.
- **Net revenue:** Sum of `order_total` for orders where `order_status NOT IN ('Cancelled', 'Returned')`.
- **14-day conversion (Query 3 & Part F):** Counts non-cancelled orders (`order_status <> 'Cancelled'`) in `(lead_created_at, lead_created_at + 14 days]`.
- **Paise detection threshold:** In an apparel catalog whose SKUs range from ₹499 to ₹4,499, `unit_price > 20,000` safely identifies paise-encoded rows (`100x` inflation) and divides by `100`.
- **Timezone:** Legacy timestamps without an explicit offset are assumed to be IST (`+05:30`), and UTC (`Z`) timestamps are converted to IST.

---

## 8. Known Limits & Unfinished Items

- Synthetic dataset (`~47.6k` rows); has not yet been stress-tested at 1M+ rows or benchmarked with `orders` range partitioning.
- Migration script (`scripts/migrate_to_3nf.py`) performs a full reload (`DROP`/`CREATE`) of the 3NF tables rather than incremental/CDC upserts.
- `paise` detection uses a static threshold (`> 20,000`), which would need adjustment if Meridian Threads launches luxury items priced above ₹20,000.

---

## 9. What I Would Do Next

1. Add a 1M-row scale test and evaluate monthly range partitioning on `orders(order_ts)` if table size grows into tens of millions of rows.
2. Convert `migrate_to_3nf.py` into idempotent incremental upserts (`ON CONFLICT DO UPDATE`) fed directly from the Problem 1 pipeline.
3. Add SQL-level integration tests that assert post-migration row counts, zero negative totals, and Query 8 ROAS reconciliation against finance totals.
"# problem2-warehouse" 
