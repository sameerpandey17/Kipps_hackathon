"""Unit tests for ThinkIT pure-stdlib /lib modules (§11)."""

from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlparse

from lib.kipps_client import KippsClient
from lib.links import sign_link, verify_link
from lib.normalize import detect_safety_risk, normalize_area, normalize_phone, normalize_trade
from lib.scoring import score_workers
from lib.state_machine import (
    build_summary,
    find_duplicate_job,
    make_job_code,
    make_otp,
    next_status,
    verify_otp,
)
from lib.time_utils import IST, is_in_send_window, parse_when


# --- Phone normalization ---
def test_normalize_phone():
    assert normalize_phone("9876543210") == "+919876543210"
    assert normalize_phone("098765-43210") == "+919876543210"
    assert normalize_phone("+91 98765 43210") == "+919876543210"
    assert normalize_phone("919876543210") == "+919876543210"


# --- Area normalization ---
def test_normalize_area_aliases_and_scripts():
    assert normalize_area("Majitha Road")["area"] == "majitha_road"
    assert normalize_area("मजीठा रोड")["area"] == "majitha_road"
    assert normalize_area("ਮਜੀਠਾ ਰੋਡ")["area"] == "majitha_road"
    assert normalize_area("B Block Ranjit Avenue")["area"] == "ranjit_avenue"
    assert normalize_area("Kacheri Chowk")["area"] == "court_road"
    assert normalize_area("Lorence Rd")["area"] == "lawrence_road"  # fuzzy
    assert normalize_area("Unknown Mars Colony")["ok"] is False


# --- Trade normalization ---
def test_normalize_trade_synonyms():
    assert normalize_trade("electrician")["trade"] == "electrician"
    assert normalize_trade(None, "AC not cooling")["trade"] == "electrician"
    assert normalize_trade(None, "pankha nahi chal raha")["trade"] == "electrician"
    assert normalize_trade(None, "bathroom tap leak and geyser issue")["trade"] == "plumber"
    assert normalize_trade(None, "need a carpenter for table")["ok"] is False


# --- Safety detection ---
def test_detect_safety_risk():
    assert detect_safety_risk("bijli ka jhatka laga")["urgent"] is True
    assert detect_safety_risk("there are sparks and burning smell")["urgent"] is True
    assert detect_safety_risk("AC not cooling properly")["urgent"] is False


# --- IST Time parsing & send window ---
def test_parse_when_ist_natural_language():
    ref = datetime(2026, 12, 14, 14, 0, tzinfo=IST)

    r1 = parse_when(when_text="kal subah", now=ref)
    assert r1["ok"] is True
    assert r1["when_iso"] == "2026-12-15T10:00:00+05:30"
    assert r1["urgency"] == "scheduled"

    r2 = parse_when(when_text="kal subah 10 baje", now=ref)
    assert r2["ok"] is True
    assert r2["when_iso"] == "2026-12-15T10:00:00+05:30"

    r3 = parse_when(when_text="tomorrow 5:30 pm", now=ref)
    assert r3["ok"] is True
    assert r3["when_iso"] == "2026-12-15T17:30:00+05:30"

    r4 = parse_when(when_text="abhi chahiye", now=ref)
    assert r4["ok"] is True
    assert r4["urgency"] == "now"

    r_past = parse_when(when_iso="2026-12-14T11:00:00+05:30", now=ref)
    assert r_past["ok"] is False
    assert "past" in r_past["error"].lower()


def test_send_window():
    assert is_in_send_window(datetime(2026, 12, 14, 9, 0, tzinfo=IST)) is True
    assert is_in_send_window(datetime(2026, 12, 14, 19, 59, tzinfo=IST)) is True
    assert is_in_send_window(datetime(2026, 12, 14, 20, 0, tzinfo=IST)) is False
    assert is_in_send_window(datetime(2026, 12, 14, 8, 59, tzinfo=IST)) is False
    assert is_in_send_window(datetime(2026, 12, 14, 22, 0, tzinfo=IST), force=True) is True


# --- Scoring & ranking ---
def test_score_workers_deterministic_and_filters():
    workers = [
        {
            "id": "1",
            "phone_number": "+919900001001",
            "first_name": "Ravi",
            "last_name": "Sharma",
            "custom_fields": {
                "trade": "electrician",
                "primary_area": "majitha_road",
                "service_areas": "majitha_road,ranjit_avenue",
                "available": True,
                "rating": 4.8,
                "response_rate": 0.92,
                "min_charge_inr": 300,
                "current_job_code": "",
            },
        },
        {
            "id": "2",
            "phone_number": "+919900001002",
            "first_name": "Harpreet",
            "last_name": "Singh",
            "custom_fields": {
                "trade": "electrician",
                "primary_area": "ranjit_avenue",
                "service_areas": "ranjit_avenue,majitha_road",
                "available": True,
                "rating": 4.6,
                "response_rate": 0.88,
                "min_charge_inr": 250,
                "current_job_code": "",
            },
        },
        {
            "id": "3",
            "phone_number": "+919900001004",
            "first_name": "Busy",
            "last_name": "Worker",
            "custom_fields": {
                "trade": "electrician",
                "primary_area": "majitha_road",
                "service_areas": "majitha_road",
                "available": False,
                "rating": 4.9,
                "response_rate": 0.95,
                "min_charge_inr": 200,
                "current_job_code": "",
            },
        },
    ]

    job = {
        "trade": "electrician",
        "area": "majitha_road",
        "budget_max_inr": 500,
        "budget_flexible": False,
        "urgency": "scheduled",
    }
    res = score_workers(workers, job)
    assert [c["phone_number"] for c in res["candidates"]] == ["+919900001001", "+919900001002"]
    assert "primary area" in res["candidates"][0]["why"]

    # Budget too low excludes Ravi (300) when budget is 260
    res_low = score_workers(workers, {**job, "budget_max_inr": 260})
    assert [c["phone_number"] for c in res_low["candidates"]] == ["+919900001002"]
    assert res_low["excluded_for_budget"] == 1
    assert res_low["lowest_min_charge"] == 250


def test_score_workers_tie_break():
    w1 = {
        "phone_number": "+919900001009",
        "first_name": "A",
        "custom_fields": {
            "trade": "plumber",
            "primary_area": "court_road",
            "available": True,
            "rating": 4.5,
            "response_rate": 0.8,
            "min_charge_inr": 200,
        },
    }
    w2 = {
        "phone_number": "+919900001001",
        "first_name": "B",
        "custom_fields": {
            "trade": "plumber",
            "primary_area": "court_road",
            "available": True,
            "rating": 4.5,
            "response_rate": 0.8,
            "min_charge_inr": 200,
        },
    }
    res = score_workers([w1, w2], {"trade": "plumber", "area": "court_road", "budget_max_inr": 300})
    assert [c["phone_number"] for c in res["candidates"]] == ["+919900001001", "+919900001009"]


# --- Signed links ---
def test_sign_and_verify_link():
    secret = "super-secret"
    url = sign_link(
        "https://demo.n8n.cloud",
        "/webhook/worker-response",
        {"j": "J-20261214-0001", "w": "+919900001001", "a": "accept"},
        secret=secret,
        ttl_minutes=30,
        now_ts=1_700_000_000,
    )
    parsed = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert verify_link(parsed, secret, now_ts=1_700_000_100)["ok"] is True

    # Tampered action fails
    tampered = {**parsed, "a": "decline"}
    assert verify_link(tampered, secret, now_ts=1_700_000_100)["reason"] == "invalid_signature"

    # Expired fails
    assert verify_link(parsed, secret, now_ts=1_700_009_999)["reason"] == "expired"


# --- State machine, OTP, summary, idempotency ---
def test_state_machine_and_otp():
    assert next_status("NEW", "DISPATCHING")["ok"] is True
    assert next_status("OFFERED", "BOOKED")["ok"] is True
    assert next_status("BOOKED", "NEW")["ok"] is False
    assert next_status("RATED", "COMPLETED")["ok"] is False

    otp = make_otp()
    assert len(otp) == 4 and otp.isdigit()
    assert verify_otp("4829", "4829", 0)["ok"] is True
    r1 = verify_otp("4829", "0000", 0)
    assert r1["ok"] is False and r1["escalate"] is False and r1["tries"] == 1
    r3 = verify_otp("4829", "0000", 2)
    assert r3["ok"] is False and r3["escalate"] is True and r3["tries"] == 3


def test_job_code_summary_and_idempotency():
    ref = datetime(2026, 12, 14, 15, 0, tzinfo=IST)
    assert make_job_code(7, ref) == "J-20261214-0007"

    summary = build_summary(
        {
            "trade": "electrician",
            "area_display": "Majitha Road",
            "when_text": "Tue 10:00",
            "budget_max_inr": 500,
            "work_description": "AC not cooling",
        }
    )
    assert len(summary) <= 120
    assert "Electrician" in summary and "Majitha Road" in summary

    existing = [
        {
            "job_code": "J-20261214-0001",
            "created_at": (ref - timedelta(minutes=5)).isoformat(),
            "customer_phone": "+919800000001",
            "work_description": "AC not cooling",
            "when_iso": "2026-12-15T10:00:00+05:30",
        }
    ]
    dup = find_duplicate_job(
        existing,
        "+919800000001",
        "  ac   not cooling ",
        "2026-12-15T10:00:00+05:30",
        now=ref,
    )
    assert dup is not None and dup["job_code"] == "J-20261214-0001"

    no_dup = find_duplicate_job(
        existing,
        "+919800000001",
        "AC not cooling",
        "2026-12-15T10:00:00+05:30",
        now=ref + timedelta(minutes=15),
    )
    assert no_dup is None


def test_kipps_client_dry_run():
    client = KippsClient(base_url="http://127.0.0.1:9999", api_key="test", dry_run=True)
    res = client.trigger_inbound_campaign("camp-1", "+919900001001", {"offer_summary": "Test"})
    assert res["dry_run"] is True
    assert len(client.dry_run_log) == 1
    assert res["payload"]["phone"] == "+919900001001"
    assert res["payload"]["phone_number"] == "+919900001001"
