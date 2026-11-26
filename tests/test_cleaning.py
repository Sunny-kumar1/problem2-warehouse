"""Unit tests for legacy data cleaning and normalization helpers."""

from decimal import Decimal
from pathlib import Path
import sys

sys.path.append(str(Path(__file__).resolve().parent.parent / "scripts"))

from migrate_to_3nf import (
    clean_campaign_name,
    clean_email,
    clean_gst,
    clean_int,
    clean_phone,
    clean_platform,
    clean_state,
    normalize_money,
    parse_date,
    parse_timestamp,
)


def test_clean_phone_variants():
    assert clean_phone("+91 98765 43210") == "9876543210"
    assert clean_phone("09876543210") == "9876543210"
    assert clean_phone("98765-43210") == "9876543210"
    assert clean_phone("12345") is None
    assert clean_phone(None) is None


def test_clean_platform_and_campaign():
    assert clean_platform("meta_ads") == "Meta"
    assert clean_platform("GOOGLE ADS") == "Google"
    assert clean_platform("tiktok") is None
    assert clean_campaign_name("  diwali   ethnic sale ") == "Diwali Ethnic Sale"


def test_parse_dates_and_timestamps():
    assert str(parse_date("2026-09-14")) == "2026-09-14"
    assert str(parse_date("14/09/2026")) == "2026-09-14"
    assert parse_date("not-a-date") is None

    ts_utc = parse_timestamp("2026-09-14T04:30:00Z")
    ts_ist = parse_timestamp("2026-09-14 10:00:00+05:30")
    assert ts_utc == ts_ist


def test_money_and_gst_cleaning():
    assert clean_gst("12%") == Decimal("12.00")
    assert clean_gst("5.0%") == Decimal("5.00")
    assert clean_int("12,450") == 12450
    assert clean_int("two") is None

    up, ot = normalize_money(189900.0, 212688.0)
    assert up == Decimal("1899.00")
    assert ot == Decimal("2126.88")


def test_clean_email_and_state():
    email, valid = clean_email("  PRIYA.NAIR@GMAIL.COM ")
    assert email == "priya.nair@gmail.com"
    assert valid is True

    _, bad = clean_email("not-an-email")
    assert bad is False

    assert clean_state("MH") == "Maharashtra"
    assert clean_state("Bengaluru, KA") == "Karnataka"
