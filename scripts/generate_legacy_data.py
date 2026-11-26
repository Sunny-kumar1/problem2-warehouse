"""Generate ~50,000 realistic messy rows in marketing_sales_master for Meridian Threads."""

import argparse
import random
from datetime import datetime, timedelta
from psycopg2.extras import execute_values

from db import ensure_database_exists, execute_sql_file, get_connection

SEED = 42

CAMPAIGNS = [
    ("Meta", "Monsoon Linen Drop"),
    ("Meta", "Festive Kurta Launch"),
    ("Meta", "Diwali Ethnic Sale"),
    ("Meta", "Weekend Chino Offer"),
    ("Meta", "Cotton Kurta Retargeting"),
    ("Meta", "Saree Festive Carousel"),
    ("Meta", "Kids Graphic Tees"),
    ("Meta", "Lookalike High AOV"),
    ("Meta", "Summer Clearance"),
    ("Meta", "Office Wear Edit"),
    ("Meta", "Influencer Reel Traffic"),
    ("Meta", "Cart Abandoners 7D"),
    ("Google", "Brand Search Exact"),
    ("Google", "Mens Linen Shirts Search"),
    ("Google", "Womens Kurtas Shopping"),
    ("Google", "Silk Sarees PMax"),
    ("Google", "Casual Trousers Search"),
    ("Google", "Festive Shopping PMax"),
    ("Google", "Kids Apparel Broad"),
    ("Google", "Competitor Menswear"),
    ("Google", "Leather Accessories Search"),
    ("Google", "Dynamic Remarketing"),
    ("Google", "EOSS Search Generic"),
    ("Google", "Wedding Season Ethnic"),
]

PRODUCTS = [
    ("MT-MSH-001", "Breezy Linen Mandarin Shirt", "Men > Shirts > Linen", 1899.00, 12),
    ("MT-MSH-002", "Classic White Linen Shirt", "Men > Shirts > Linen", 1999.00, 12),
    ("MT-MSH-003", "Indigo Oxford Button-Down", "Men > Shirts > Oxford", 1499.00, 12),
    ("MT-MSH-004", "Checked Everyday Poplin Shirt", "Men > Shirts > Casual", 949.00, 5),
    ("MT-MTR-001", "Slim Stretch Olive Chinos", "Men > Trousers > Chinos", 1699.00, 12),
    ("MT-MTR-002", "Sandstone Tapered Chinos", "Men > Trousers > Chinos", 1599.00, 12),
    ("MT-MTR-003", "Linen Drawstring Lounge Pant", "Men > Trousers > Linen", 1399.00, 12),
    ("MT-WKU-001", "Jaipur Block Print Cotton Kurta", "Women > Kurtas > Cotton", 899.00, 5),
    ("MT-WKU-002", "Pastel Chikankari Kurta", "Women > Kurtas > Cotton", 1299.00, 12),
    ("MT-WKU-003", "Festive Zari Silk Blend Kurta", "Women > Kurtas > Silk", 2499.00, 12),
    ("MT-WKU-004", "Indigo A-Line Everyday Kurta", "Women > Kurtas > Cotton", 799.00, 5),
    ("MT-WSA-001", "Kanchipuram Inspired Silk Saree", "Women > Sarees > Silk", 4499.00, 12),
    ("MT-WSA-002", "Chanderi Handloom Border Saree", "Women > Sarees > Handloom", 3299.00, 12),
    ("MT-WSA-003", "Soft Mulmul Floral Saree", "Women > Sarees > Cotton", 1799.00, 12),
    ("MT-KTS-001", "Dino Print Organic Tee", "Kids > T-Shirts > Graphic", 499.00, 5),
    ("MT-KTS-002", "Space Explorer Cotton Tee", "Kids > T-Shirts > Graphic", 549.00, 5),
    ("MT-KTS-003", "Striped Polo Kids Tee", "Kids > T-Shirts > Polo", 649.00, 5),
    ("MT-ACC-001", "Full-Grain Tan Leather Belt", "Accessories > Belts > Leather", 999.00, 12),
    ("MT-ACC-002", "Reversible Formal Belt", "Accessories > Belts > Leather", 1199.00, 12),
    ("MT-ACC-003", "Woven Cotton Pocket Square Set", "Accessories > Scarves > Cotton", 599.00, 5),
]

FIRST_NAMES = [
    "Aarav", "Priya", "Rohan", "Ananya", "Vikram", "Sneha", "Karthik", "Meera",
    "Arjun", "Divya", "Siddharth", "Kavya", "Rahul", "Pooja", "Nikhil", "Nandini",
    "Aditya", "Shruti", "Varun", "Lakshmi", "Manish", "Ritu", "Deepak", "Neha",
]
LAST_NAMES = [
    "Sharma", "Nair", "Patel", "Reddy", "Iyer", "Verma", "Kulkarni", "Menon",
    "Gupta", "Joshi", "Rao", "Singh", "Bhat", "Desai", "Chopra", "Pillai",
]

STATE_VARIANTS = {
    "Maharashtra": ["Maharashtra", "MH", "maharashtra ", "MAHARASHTRA"],
    "Karnataka": ["Karnataka", "KA", "karnataka", "Bengaluru, KA"],
    "Delhi": ["Delhi", "DL", "New Delhi", "delhi "],
    "Tamil Nadu": ["Tamil Nadu", "TN", "tamil nadu"],
    "Telangana": ["Telangana", "TS", "telangana"],
    "Gujarat": ["Gujarat", "GJ", "gujarat "],
    "Kerala": ["Kerala", "KL", "kerala"],
    "West Bengal": ["West Bengal", "WB", "west bengal"],
}

PAYMENT_MODES = ["UPI", "Card", "COD"]
STATUS_VARIANTS = [
    ("Delivered", 0.56),
    ("DELIVERED", 0.08),
    ("delivered", 0.04),
    ("Shipped", 0.09),
    ("Processing", 0.05),
    ("Cancelled", 0.05),
    ("CANCELED", 0.03),
    ("CANCELLED", 0.02),
    ("Returned", 0.05),
    ("RTO", 0.03),
]


def weighted_choice(rng: random.Random, options):
    r = rng.random()
    cum = 0.0
    for val, w in options:
        cum += w
        if r <= cum:
            return val
    return options[0][0]


def messy_platform(rng: random.Random, plat: str) -> str:
    if plat == "Meta":
        return rng.choice(["Meta", "Meta", "meta", "META", "Meta Ads", "meta_ads"])
    return rng.choice(["Google", "Google", "google", "GOOGLE", "Google Ads", "google_ads"])


def messy_campaign(rng: random.Random, name: str) -> str:
    roll = rng.random()
    if roll < 0.72:
        return name
    if roll < 0.85:
        return name.lower()
    if roll < 0.94:
        return f" {name}  "
    return name.upper()


def messy_date(rng: random.Random, dt: datetime) -> str:
    if rng.random() < 0.72:
        return dt.strftime("%Y-%m-%d")
    return dt.strftime("%d/%m/%Y")


def messy_phone(rng: random.Random, clean_10: str) -> str:
    r = rng.random()
    if r < 0.45:
        return clean_10
    if r < 0.68:
        return f"+91 {clean_10[:5]} {clean_10[5:]}"
    if r < 0.85:
        return f"0{clean_10}"
    return f"{clean_10[:5]}-{clean_10[5:]}"


def messy_lead_ts(rng: random.Random, dt: datetime) -> str:
    r = rng.random()
    if r < 0.55:
        return dt.strftime("%Y-%m-%d %H:%M:%S+05:30")
    if r < 0.85:
        utc_dt = dt - timedelta(hours=5, minutes=30)
        return utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return dt.strftime("%d/%m/%Y %H:%M")


def messy_int_str(rng: random.Random, n: int) -> str:
    if n >= 1000 and rng.random() < 0.12:
        return f"{n:,}"
    return str(n)


def messy_gst(rng: random.Random, gst: int) -> str:
    return rng.choice([str(gst), f"{gst}%", f"{gst}.0%", str(gst)])


def messy_category_path(rng: random.Random, path: str) -> str:
    if rng.random() < 0.15:
        return path.replace(" > ", ">")
    return path


def generate_rows(target_rows: int = 50000):
    rng = random.Random(SEED)
    start_date = datetime(2026, 8, 1)
    num_days = 90

    # 1. Pre-generate daily ad metrics per (campaign, day), leaving a few gap days
    ad_days = {}
    for camp_idx, (plat, cname) in enumerate(CAMPAIGNS):
        base_spend = rng.uniform(1800, 7500)
        for d in range(num_days):
            day_dt = start_date + timedelta(days=d)
            # Leave ~3 days with no spend per platform to test calendar gap-filling
            if (d in (14, 45, 73) and plat == "Meta") or (d in (21, 52, 81) and plat == "Google"):
                continue
            spend = round(base_spend * rng.uniform(0.75, 1.35), 2)
            impressions = int(spend * rng.uniform(8, 16))
            # Make a few zero-click days so Query 1 NULLIF safety is exercised
            if d in (7, 33) and camp_idx % 4 == 0:
                clicks = 0
            else:
                clicks = max(1, int(impressions * rng.uniform(0.012, 0.042)))
            ad_days[(camp_idx, d)] = {
                "platform": plat,
                "campaign": cname,
                "date": day_dt,
                "spend": spend,
                "impressions": impressions,
                "clicks": clicks,
            }

    # 2. Pre-generate ~5,600 unique customers
    customers = []
    used_phones = set()
    states = list(STATE_VARIANTS.keys())
    for i in range(5600):
        while True:
            p = f"{rng.choice(['6','7','8','9'])}{rng.randint(100000000, 999999999)}"
            if p not in used_phones:
                used_phones.add(p)
                break
        fn = rng.choice(FIRST_NAMES)
        ln = rng.choice(LAST_NAMES)
        state = rng.choice(states)
        email = f"{fn.lower()}.{ln.lower()}{rng.randint(1, 99)}@gmail.com"
        customers.append({
            "phone": p,
            "name": f"{fn} {ln}",
            "email": email,
            "state": state,
        })

    # 3. Pre-generate ~8,500 leads (including ~450 duplicate phones & ~3% invalid phones/emails)
    leads = []
    customer_leads = {}
    for idx in range(1, 8501):
        lead_id = f"LD-{100000 + idx}"
        day_offset = rng.randint(0, num_days - 1)
        camp_idx = rng.randrange(len(CAMPAIGNS))
        # Ensure lead falls on an active campaign day when possible
        if (camp_idx, day_offset) not in ad_days:
            day_offset = max(0, day_offset - 1)

        lead_dt = start_date + timedelta(
            days=day_offset,
            hours=rng.randint(7, 23),
            minutes=rng.randint(0, 59),
            seconds=rng.randint(0, 59),
        )
        cust_idx = rng.randrange(len(customers))
        cust = customers[cust_idx]

        # 2% bad phone, 4% bad email
        bad_phone = rng.random() < 0.02
        bad_email = rng.random() < 0.04
        raw_phone = rng.choice(["99999", "invalid", None]) if bad_phone else messy_phone(rng, cust["phone"])
        if bad_email:
            raw_email = rng.choice(["not-an-email", "missing_at.com", None])
        elif rng.random() < 0.15:
            raw_email = cust["email"].upper()
        else:
            raw_email = cust["email"]

        lead_rec = {
            "lead_id": lead_id,
            "cust_idx": cust_idx if not bad_phone else None,
            "name": cust["name"],
            "raw_phone": raw_phone,
            "raw_email": raw_email,
            "state": cust["state"],
            "camp_idx": camp_idx,
            "day_offset": day_offset,
            "lead_dt": lead_dt,
            "converted": False,
        }
        leads.append(lead_rec)
        if not bad_phone:
            customer_leads.setdefault(cust_idx, []).append(lead_rec)

    for cust_idx in customer_leads:
        customer_leads[cust_idx].sort(key=lambda x: x["lead_dt"])

    rows = []

    def make_ad_fields(camp_idx: int, day_offset: int):
        ad = ad_days.get((camp_idx, day_offset))
        if not ad:
            plat, cname = CAMPAIGNS[camp_idx]
            dt = start_date + timedelta(days=day_offset)
            return (
                messy_date(rng, dt),
                messy_platform(rng, plat),
                messy_campaign(rng, cname),
                None,
                None,
                None,
            )
        return (
            messy_date(rng, ad["date"]),
            messy_platform(rng, ad["platform"]),
            messy_campaign(rng, ad["campaign"]),
            ad["spend"],
            messy_int_str(rng, ad["impressions"]),
            messy_int_str(rng, ad["clicks"]),
        )

    # 4. Generate orders (~20,500 orders -> ~42,000 item rows)
    order_seq = 1
    used_ad_days = set()
    while len(rows) < target_rows - 6500:
        order_id = f"ORD-{20260000 + order_seq}"
        order_seq += 1
        cust_idx = rng.randrange(len(customers))
        cust = customers[cust_idx]
        c_leads = customer_leads.get(cust_idx, [])

        # Choose order timestamp: 75% after a lead (often within 14 days), 25% unattributed
        if c_leads and rng.random() < 0.78:
            chosen_lead = rng.choice(c_leads)
            # 60% within 14 days, 40% between 15 and 35 days
            if rng.random() < 0.62:
                delta_days = rng.uniform(0.05, 13.5)
            else:
                delta_days = rng.uniform(14.5, 35.0)
            order_dt = chosen_lead["lead_dt"] + timedelta(days=delta_days)
            if order_dt > start_date + timedelta(days=num_days - 1, hours=23):
                order_dt = start_date + timedelta(days=num_days - 1, hours=rng.randint(10, 22))
            chosen_lead["converted"] = True
            camp_idx = chosen_lead["camp_idx"]
            day_offset = min(num_days - 1, max(0, (order_dt.date() - start_date.date()).days))
            lead_id = chosen_lead["lead_id"]
            lead_phone = messy_phone(rng, cust["phone"])
            lead_email = chosen_lead["raw_email"]
            lead_ts_str = messy_lead_ts(rng, chosen_lead["lead_dt"])
        else:
            # Unattributed order (either customer has no lead or ordered before earliest lead)
            if c_leads:
                earliest = c_leads[0]["lead_dt"]
                max_days = max(0, (earliest.date() - start_date.date()).days - 1)
                day_offset = rng.randint(0, max_days) if max_days > 0 else 0
                order_dt = start_date + timedelta(days=day_offset, hours=rng.randint(8, 22))
                if order_dt >= earliest:
                    order_dt = earliest - timedelta(hours=2)
            else:
                day_offset = rng.randint(0, num_days - 1)
                order_dt = start_date + timedelta(days=day_offset, hours=rng.randint(8, 22))
            camp_idx = rng.randrange(len(CAMPAIGNS))
            lead_id = None
            lead_phone = messy_phone(rng, cust["phone"])
            lead_email = cust["email"]
            lead_ts_str = None

        if (camp_idx, day_offset) not in ad_days:
            # Pick an existing ad day for that campaign so spend doesn't look strange
            day_offset = max(0, min(num_days - 1, day_offset))

        used_ad_days.add((camp_idx, day_offset))
        rec_date_str, plat_str, camp_str, ad_spend, impr_str, clk_str = make_ad_fields(camp_idx, day_offset)

        n_items = weighted_choice(rng, [(1, 0.48), (2, 0.36), (3, 0.16)])
        picked_products = rng.sample(PRODUCTS, n_items)

        is_paise = rng.random() < 0.015
        item_lines = []
        calc_total = 0.0
        for sku, pname, cpath, price, gst in picked_products:
            qty = rng.choices([1, 2, 3], weights=[0.7, 0.22, 0.08])[0]
            line_val = round(qty * price * (1 + gst / 100.0), 2)
            calc_total += line_val
            item_lines.append((sku, pname, cpath, qty, price, gst))

        calc_total = round(calc_total, 2)
        status_str = weighted_choice(rng, STATUS_VARIANTS)
        pay_str = rng.choices(PAYMENT_MODES, weights=[0.52, 0.26, 0.22])[0]
        state_str = rng.choice(STATE_VARIANTS[cust["state"]])
        order_date_str = messy_date(rng, order_dt)

        for sku, pname, cpath, qty, price, gst in item_lines:
            up_val = price * 100.0 if is_paise else price
            ot_val = round(calc_total * 100.0, 2) if is_paise else calc_total
            rows.append((
                rec_date_str,
                plat_str,
                camp_str,
                ad_spend,
                impr_str,
                clk_str,
                lead_id,
                cust["name"],
                lead_phone,
                lead_email,
                lead_ts_str,
                order_id,
                order_date_str,
                state_str,
                sku,
                pname,
                messy_category_path(rng, cpath),
                str(qty),
                up_val,
                messy_gst(rng, gst),
                ot_val,
                pay_str,
                status_str,
            ))

    # 5. Add unconverted lead rows (leads without orders)
    for lrec in leads:
        if not lrec["converted"] and len(rows) < target_rows - 1500:
            rec_date_str, plat_str, camp_str, ad_spend, impr_str, clk_str = make_ad_fields(
                lrec["camp_idx"], lrec["day_offset"]
            )
            used_ad_days.add((lrec["camp_idx"], lrec["day_offset"]))
            rows.append((
                rec_date_str,
                plat_str,
                camp_str,
                ad_spend,
                impr_str,
                clk_str,
                lrec["lead_id"],
                lrec["name"],
                lrec["raw_phone"],
                lrec["raw_email"],
                messy_lead_ts(rng, lrec["lead_dt"]),
                None,
                None,
                rng.choice(STATE_VARIANTS[lrec["state"]]),
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
            ))

    # 6. Ensure every active ad_day appears at least once so no spend day is lost
    for (camp_idx, day_offset), ad in ad_days.items():
        if (camp_idx, day_offset) not in used_ad_days or len(rows) < target_rows - 120:
            rec_date_str, plat_str, camp_str, ad_spend, impr_str, clk_str = make_ad_fields(camp_idx, day_offset)
            rows.append((
                rec_date_str,
                plat_str,
                camp_str,
                ad_spend,
                impr_str,
                clk_str,
                None, None, None, None, None,
                None, None, None, None, None, None,
                None, None, None, None, None, None,
            ))
            if len(rows) >= target_rows - 80 and (camp_idx, day_offset) in used_ad_days:
                continue

    # 7. Inject intentional bad/duplicate rows (~100 rows) for audit & reject table
    # Duplicate order_item rows
    order_sample = [r for r in rows if r[11] is not None][:50]
    rows.extend(order_sample)

    # Corrupt ad rows (negative spend or clicks > impressions)
    for i in range(20):
        dt = start_date + timedelta(days=i)
        plat, cname = CAMPAIGNS[i % len(CAMPAIGNS)]
        rows.append((
            dt.strftime("%Y-%m-%d"), plat, cname,
            -250.0 if i % 2 == 0 else 1200.0,
            "1000", "1500" if i % 2 == 1 else "50",
            None, None, None, None, None,
            None, None, None, None, None, None,
            None, None, None, None, None, None,
        ))

    # Corrupt order rows (qty <= 0 or bad text qty)
    for i in range(25):
        dt = start_date + timedelta(days=i)
        plat, cname = CAMPAIGNS[i % len(CAMPAIGNS)]
        cust = customers[i]
        sku, pname, cpath, price, gst = PRODUCTS[i % len(PRODUCTS)]
        rows.append((
            dt.strftime("%Y-%m-%d"), plat, cname,
            2500.0, "15000", "300",
            None, cust["name"], cust["phone"], cust["email"], None,
            f"ORD-BAD-{i}", dt.strftime("%Y-%m-%d"), cust["state"],
            sku, pname, cpath,
            rng.choice(["0", "-1", "two"]),
            price, f"{gst}%", price, "UPI", "Delivered",
        ))

    # Trim or pad to close to target_rows
    rng.shuffle(rows)
    return rows


def main():
    parser = argparse.ArgumentParser(description="Seed ~50,000 messy rows into marketing_sales_master")
    parser.add_argument("--rows", type=int, default=50000, help="Approximate number of rows to generate")
    args = parser.parse_args()

    ensure_database_exists()
    conn = get_connection()
    try:
        execute_sql_file(conn, "sql/00_legacy_table.sql")
        rows = generate_rows(target_rows=args.rows)

        insert_sql = """
            INSERT INTO marketing_sales_master (
                record_date, platform, campaign_name, ad_spend, impressions, clicks,
                lead_id, lead_name, lead_phone, lead_email, lead_created_at,
                order_id, order_date, customer_state, product_sku, product_name,
                category_path, qty, unit_price, gst_percent, order_total,
                payment_mode, order_status
            ) VALUES %s
        """
        with conn.cursor() as cur:
            execute_values(cur, insert_sql, rows, page_size=2000)
        conn.commit()
        print(f"Inserted {len(rows):,} messy rows into marketing_sales_master.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
