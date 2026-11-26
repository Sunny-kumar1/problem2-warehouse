"""Migrate and clean data from marketing_sales_master into the 3NF warehouse schema."""

from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation
import json
import re

from db import execute_sql_file, get_connection

IST = timezone(timedelta(hours=5, minutes=30))
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
PHONE_RE = re.compile(r"^[6-9]\d{9}$")

STATE_MAP = {
    "mh": "Maharashtra",
    "maharashtra": "Maharashtra",
    "ka": "Karnataka",
    "karnataka": "Karnataka",
    "bengaluru, ka": "Karnataka",
    "dl": "Delhi",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "tn": "Tamil Nadu",
    "tamil nadu": "Tamil Nadu",
    "ts": "Telangana",
    "telangana": "Telangana",
    "gj": "Gujarat",
    "gujarat": "Gujarat",
    "kl": "Kerala",
    "kerala": "Kerala",
    "wb": "West Bengal",
    "west bengal": "West Bengal",
}

STATUS_MAP = {
    "delivered": "Delivered",
    "shipped": "Shipped",
    "processing": "Processing",
    "cancelled": "Cancelled",
    "canceled": "Cancelled",
    "returned": "Returned",
    "rto": "Returned",
}

PAYMENT_MAP = {
    "upi": "UPI",
    "card": "Card",
    "cod": "COD",
}


def clean_platform(raw: str | None) -> str | None:
    if not raw:
        return None
    val = raw.strip().lower().replace("_", " ")
    if "meta" in val:
        return "Meta"
    if "google" in val:
        return "Google"
    return None


def clean_campaign_name(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = " ".join(raw.strip().split())
    return cleaned.title() if cleaned else None


def parse_date(raw: str | None):
    if not raw:
        return None
    txt = raw.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(txt, fmt).date()
        except ValueError:
            continue
    return None


def parse_timestamp(raw: str | None):
    if not raw:
        return None
    txt = raw.strip()
    try:
        if txt.endswith("Z"):
            return datetime.fromisoformat(txt.replace("Z", "+00:00")).astimezone(IST)
        dt = datetime.fromisoformat(txt)
        return dt if dt.tzinfo else dt.replace(tzinfo=IST)
    except ValueError:
        pass
    for fmt in ("%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(txt, fmt).replace(tzinfo=IST)
        except ValueError:
            continue
    d = parse_date(txt)
    if d:
        return datetime(d.year, d.month, d.day, 12, 0, 0, tzinfo=IST)
    return None


def clean_phone(raw: str | None) -> str | None:
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits if PHONE_RE.match(digits) else None


def clean_email(raw: str | None) -> tuple[str | None, bool]:
    if not raw:
        return None, False
    val = raw.strip().lower()
    if EMAIL_RE.match(val):
        return val, True
    return val[:200], False


def clean_state(raw: str | None) -> str | None:
    if not raw:
        return None
    key = " ".join(raw.strip().lower().split())
    return STATE_MAP.get(key, raw.strip().title())


def clean_int(raw: str | None) -> int | None:
    if raw is None:
        return None
    txt = raw.strip().replace(",", "")
    if re.match(r"^-?\d+$", txt):
        return int(txt)
    return None


def clean_gst(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    txt = raw.strip().replace("%", "")
    try:
        val = Decimal(txt)
        if Decimal("0") <= val <= Decimal("28"):
            return val.quantize(Decimal("0.01"))
    except InvalidOperation:
        pass
    return None


def normalize_money(raw_unit_price: float | None, raw_order_total: float | None):
    """Convert FLOAT to Decimal and fix accidental paise values (> 20,000 for apparel)."""
    if raw_unit_price is None:
        return None, None
    up = Decimal(str(raw_unit_price))
    ot = Decimal(str(raw_order_total)) if raw_order_total is not None else Decimal("0")
    if up > Decimal("20000"):
        up = (up / Decimal("100")).quantize(Decimal("0.01"))
        ot = (ot / Decimal("100")).quantize(Decimal("0.01"))
    else:
        up = up.quantize(Decimal("0.01"))
        ot = ot.quantize(Decimal("0.01"))
    return up, ot


def row_to_dict(cols, row):
    return {c: (str(v) if isinstance(v, (datetime,)) else v) for c, v in zip(cols, row)}


def migrate():
    from psycopg2.extras import execute_values

    conn = get_connection()
    try:
        # 1. Recreate clean 3NF tables
        execute_sql_file(conn, "sql/02_schema_3nf.sql")

        # Capture before-migration legacy totals
        with conn.cursor() as cur:
            cur.execute("""
                SELECT
                    COUNT(*),
                    ROUND(COALESCE(SUM(ad_spend), 0)::numeric, 2),
                    ROUND(COALESCE(SUM(order_total), 0)::numeric, 2)
                FROM marketing_sales_master
            """)
            legacy_rows, legacy_naive_spend, legacy_naive_order_total = cur.fetchone()

            cur.execute("SELECT * FROM marketing_sales_master ORDER BY id")
            col_names = [d[0] for d in cur.description]
            raw_rows = cur.fetchall()

        campaigns_set = {}          # (platform, campaign_name) -> None
        ad_spend_map = {}           # ((platform, campaign_name), spend_date) -> (spend, impr, clicks)
        customers_map = {}          # phone -> {name, email, state}
        leads_map = {}              # lead_id -> {...}
        categories_paths = set()    # tuple of category levels
        products_map = {}           # sku -> {name, cat_tuple, price, gst}
        orders_map = {}             # order_id -> {phone, order_ts, payment_mode, status}
        order_items_map = {}        # (order_id, sku) -> {qty, unit_price, gst}
        rejected = []

        for row in raw_rows:
            r = dict(zip(col_names, row))
            legacy_id = r["id"]

            # --- A. Campaign + Daily Ad Spend ---
            plat = clean_platform(r["platform"])
            cname = clean_campaign_name(r["campaign_name"])
            rec_date = parse_date(r["record_date"])

            if plat and cname:
                campaigns_set[(plat, cname)] = True

            if r["ad_spend"] is not None or r["impressions"] is not None or r["clicks"] is not None:
                impr = clean_int(r["impressions"])
                clk = clean_int(r["clicks"])
                spend_val = Decimal(str(r["ad_spend"])).quantize(Decimal("0.01")) if r["ad_spend"] is not None else None

                if not (plat and cname and rec_date):
                    rejected.append((legacy_id, "ad_spend", "Missing/invalid platform, campaign, or record_date", json.dumps(r)))
                elif spend_val is None or spend_val < 0:
                    rejected.append((legacy_id, "ad_spend", f"Negative or null ad_spend: {r['ad_spend']}", json.dumps(r)))
                elif impr is None or impr < 0 or clk is None or clk < 0 or clk > impr:
                    rejected.append((legacy_id, "ad_spend", f"Invalid impressions/clicks ({r['impressions']}/{r['clicks']})", json.dumps(r)))
                else:
                    key = ((plat, cname), rec_date)
                    # Deduplicate repeated daily ad rows: keep valid non-zero metrics
                    prev = ad_spend_map.get(key)
                    if prev is None or (prev[0] == 0 and spend_val > 0):
                        ad_spend_map[key] = (spend_val, impr, clk)

            # --- B. Customer ---
            phone = clean_phone(r["lead_phone"])
            email_val, is_email_ok = clean_email(r["lead_email"])
            state_val = clean_state(r["customer_state"])
            if phone:
                existing_cust = customers_map.get(phone)
                if existing_cust is None:
                    customers_map[phone] = {
                        "full_name": r["lead_name"].strip() if r["lead_name"] else None,
                        "email": email_val if is_email_ok else None,
                        "state": state_val,
                    }
                else:
                    if not existing_cust["email"] and is_email_ok:
                        existing_cust["email"] = email_val
                    if not existing_cust["state"] and state_val:
                        existing_cust["state"] = state_val

            # --- C. Lead ---
            if r["lead_id"]:
                lead_ts = parse_timestamp(r["lead_created_at"])
                if not (plat and cname and lead_ts):
                    rejected.append((legacy_id, "lead", "Missing campaign or unparseable lead_created_at", json.dumps(r)))
                elif r["lead_id"] not in leads_map:
                    leads_map[r["lead_id"]] = {
                        "phone": phone,
                        "camp_key": (plat, cname),
                        "lead_name": r["lead_name"].strip() if r["lead_name"] else None,
                        "email": email_val,
                        "is_phone_valid": phone is not None,
                        "is_email_valid": is_email_ok,
                        "lead_created_at": lead_ts,
                    }

            # --- D. Order & Order Items ---
            if r["order_id"]:
                order_ts = parse_timestamp(r["order_date"])
                qty = clean_int(r["qty"])
                gst = clean_gst(r["gst_percent"])
                up, ot = normalize_money(r["unit_price"], r["order_total"])
                status = STATUS_MAP.get((r["order_status"] or "").strip().lower())
                pay = PAYMENT_MAP.get((r["payment_mode"] or "").strip().lower())

                if not phone:
                    rejected.append((legacy_id, "order", f"Missing/invalid customer phone: {r['lead_phone']}", json.dumps(r)))
                    continue
                if not order_ts:
                    rejected.append((legacy_id, "order", f"Unparseable order_date: {r['order_date']}", json.dumps(r)))
                    continue
                if not status or not pay:
                    rejected.append((legacy_id, "order", f"Invalid status/payment_mode: {r['order_status']}/{r['payment_mode']}", json.dumps(r)))
                    continue
                if not r["product_sku"] or not r["category_path"]:
                    rejected.append((legacy_id, "order_item", "Missing product_sku or category_path", json.dumps(r)))
                    continue
                if qty is None or qty <= 0 or up is None or up <= 0 or gst is None:
                    rejected.append((legacy_id, "order_item", f"Invalid qty/price/gst ({r['qty']}/{r['unit_price']}/{r['gst_percent']})", json.dumps(r)))
                    continue

                oi_key = (r["order_id"], r["product_sku"].strip())
                if oi_key in order_items_map:
                    rejected.append((legacy_id, "order_item", f"Duplicate (order_id, product_sku): {oi_key}", json.dumps(r)))
                    continue

                cat_parts = tuple(p.strip().title() for p in r["category_path"].split(">") if p.strip())
                if not cat_parts:
                    rejected.append((legacy_id, "order_item", f"Empty category_path: {r['category_path']}", json.dumps(r)))
                    continue
                categories_paths.add(cat_parts)

                sku = r["product_sku"].strip()
                if sku not in products_map:
                    products_map[sku] = {
                        "name": (r["product_name"] or sku).strip(),
                        "cat_tuple": cat_parts,
                        "price": up,
                        "gst": gst,
                    }

                if r["order_id"] not in orders_map:
                    orders_map[r["order_id"]] = {
                        "phone": phone,
                        "order_ts": order_ts,
                        "payment_mode": pay,
                        "order_status": status,
                    }

                order_items_map[oi_key] = {
                    "qty": qty,
                    "unit_price": up,
                    "gst": gst,
                }

        # Recompute clean order_total per order from validated items
        order_totals = {}
        for (oid, _sku), item in order_items_map.items():
            line_tot = (item["qty"] * item["unit_price"] * (Decimal("1") + item["gst"] / Decimal("100"))).quantize(Decimal("0.01"))
            order_totals[oid] = order_totals.get(oid, Decimal("0.00")) + line_tot

        # --- Load into 3NF tables ---
        with conn.cursor() as cur:
            # 1. Campaigns
            camp_rows = sorted(campaigns_set.keys())
            execute_values(
                cur,
                "INSERT INTO campaigns (platform, campaign_name) VALUES %s RETURNING campaign_id, platform, campaign_name",
                camp_rows,
            )
            cur.execute("SELECT campaign_id, platform, campaign_name FROM campaigns")
            camp_id_map = {(plat, cname): cid for cid, plat, cname in cur.fetchall()}

            # 2. Daily ad spend
            spend_rows = [
                (camp_id_map[ckey], sdate, spend, impr, clk)
                for (ckey, sdate), (spend, impr, clk) in ad_spend_map.items()
            ]
            execute_values(
                cur,
                "INSERT INTO daily_ad_spend (campaign_id, spend_date, ad_spend, impressions, clicks) VALUES %s",
                spend_rows,
                page_size=2000,
            )

            # 3. Customers
            cust_rows = [
                (phone, info["full_name"], info["email"], info["state"])
                for phone, info in customers_map.items()
            ]
            execute_values(
                cur,
                "INSERT INTO customers (phone, full_name, email, customer_state) VALUES %s",
                cust_rows,
                page_size=2000,
            )
            cur.execute("SELECT customer_id, phone FROM customers")
            cust_id_map = {phone: cid for cid, phone in cur.fetchall()}

            # 4. Leads
            lead_rows = [
                (
                    lid,
                    cust_id_map.get(info["phone"]) if info["phone"] else None,
                    camp_id_map[info["camp_key"]],
                    info["lead_name"],
                    info["phone"],
                    info["email"],
                    info["is_phone_valid"],
                    info["is_email_valid"],
                    info["lead_created_at"],
                )
                for lid, info in leads_map.items()
            ]
            execute_values(
                cur,
                """
                INSERT INTO leads (
                    lead_id, customer_id, campaign_id, lead_name, phone_clean,
                    email_clean, is_phone_valid, is_email_valid, lead_created_at
                ) VALUES %s
                """,
                lead_rows,
                page_size=2000,
            )

            # 5. Categories (insert level by level so parent_category_id exists)
            cat_id_map = {}  # tuple -> category_id
            max_depth = max((len(t) for t in categories_paths), default=0)
            for lvl in range(1, max_depth + 1):
                prefixes = sorted({t[:lvl] for t in categories_paths if len(t) >= lvl})
                for pref in prefixes:
                    parent_id = cat_id_map.get(pref[:-1]) if lvl > 1 else None
                    cur.execute(
                        """
                        INSERT INTO categories (category_name, parent_category_id, level)
                        VALUES (%s, %s, %s)
                        RETURNING category_id
                        """,
                        (pref[-1], parent_id, lvl),
                    )
                    cat_id_map[pref] = cur.fetchone()[0]

            # 6. Products
            prod_rows = [
                (sku, info["name"], cat_id_map[info["cat_tuple"]], info["price"], info["gst"])
                for sku, info in products_map.items()
            ]
            execute_values(
                cur,
                """
                INSERT INTO products (
                    product_sku, product_name, category_id, catalog_unit_price, default_gst_percent
                ) VALUES %s
                """,
                prod_rows,
            )
            cur.execute("SELECT product_id, product_sku FROM products")
            prod_id_map = {sku: pid for pid, sku in cur.fetchall()}

            # 7. Orders
            order_rows = [
                (
                    oid,
                    cust_id_map[info["phone"]],
                    info["order_ts"],
                    info["payment_mode"],
                    info["order_status"],
                    order_totals[oid],
                )
                for oid, info in orders_map.items()
                if oid in order_totals
            ]
            execute_values(
                cur,
                """
                INSERT INTO orders (
                    order_id, customer_id, order_ts, payment_mode, order_status, order_total
                ) VALUES %s
                """,
                order_rows,
                page_size=2000,
            )

            # 8. Order items
            oi_rows = [
                (oid, prod_id_map[sku], item["qty"], item["unit_price"], item["gst"])
                for (oid, sku), item in order_items_map.items()
                if oid in orders_map
            ]
            execute_values(
                cur,
                """
                INSERT INTO order_items (order_id, product_id, qty, unit_price, gst_percent)
                VALUES %s
                """,
                oi_rows,
                page_size=2000,
            )

            # 9. Rejected rows
            if rejected:
                execute_values(
                    cur,
                    """
                    INSERT INTO rejected_legacy_rows (legacy_row_id, reject_stage, reject_reason, raw_payload)
                    VALUES %s
                    """,
                    rejected,
                    page_size=1000,
                )

            # Final reconciliation query
            cur.execute("SELECT COUNT(*), ROUND(COALESCE(SUM(ad_spend), 0)::numeric, 2) FROM daily_ad_spend")
            clean_spend_rows, clean_total_spend = cur.fetchone()

            cur.execute("SELECT COUNT(*), ROUND(COALESCE(SUM(order_total), 0)::numeric, 2) FROM orders")
            clean_orders, clean_order_total = cur.fetchone()

            cur.execute("SELECT COUNT(*) FROM order_items")
            clean_order_items = cur.fetchone()[0]

        conn.commit()

        print("=== Migration Summary (Before vs After) ===")
        print(f"Legacy master rows        : {legacy_rows:,}")
        print(f"Campaigns                 : {len(camp_rows):,}")
        print(f"Daily ad spend rows       : {clean_spend_rows:,}")
        print(f"Customers                 : {len(cust_rows):,}")
        print(f"Leads                     : {len(lead_rows):,}")
        print(f"Categories                : {len(cat_id_map):,}")
        print(f"Products                  : {len(prod_rows):,}")
        print(f"Orders                    : {clean_orders:,}")
        print(f"Order items               : {clean_order_items:,}")
        print(f"Rejected legacy rows      : {len(rejected):,}")
        print("--- Financial Totals ---")
        print(f"Legacy naive ad_spend     : INR {legacy_naive_spend:,.2f}")
        print(f"Clean 3NF ad_spend        : INR {clean_total_spend:,.2f}")
        print(f"Legacy naive order_total  : INR {legacy_naive_order_total:,.2f}")
        print(f"Clean 3NF order_total     : INR {clean_order_total:,.2f}")
    finally:
        conn.close()


if __name__ == "__main__":
    migrate()
