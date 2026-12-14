"""End-to-end scenario tests T1–T11 (§11) running ThinkITOrchestrator against FastAPI /mock."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from lib.kipps_client import KippsApiError, KippsClient
from lib.time_utils import IST
from lib.workflows import InMemorySheetStore, ThinkITOrchestrator
from mock.server import app, state
from scripts.seed_workers import run_seed
from scripts.setup_kipps import run_setup

SEED_CSV = Path(__file__).resolve().parent.parent / "data" / "seed.csv"
DAY_TIME = datetime(2026, 12, 14, 14, 0, tzinfo=IST)  # inside 09:00-20:00 IST
NIGHT_TIME = datetime(2026, 12, 14, 22, 30, tzinfo=IST)  # outside send window
MORNING_TIME = datetime(2026, 12, 15, 9, 5, tzinfo=IST)  # queue release window


class MockTransportKippsClient(KippsClient):
    """Routes KippsClient HTTP calls directly through FastAPI TestClient (real routes, zero network)."""

    def __init__(self, test_client: TestClient, dry_run: bool = False) -> None:
        super().__init__(base_url="http://mock", api_key="mock-api-key", dry_run=dry_run)
        self._tc = test_client

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | list[Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> Any:
        headers = {"Authorization": f"Api-Key {self.api_key}"}
        if extra_headers:
            headers.update(extra_headers)
        url = "/" + path.lstrip("/")
        resp = self._tc.request(method.upper(), url, json=body, headers=headers)
        if resp.status_code >= 400:
            raise KippsApiError(resp.status_code, resp.text, resp.text)
        return resp.json() if resp.content else {}


def _env() -> tuple[TestClient, MockTransportKippsClient, InMemorySheetStore, ThinkITOrchestrator]:
    state.reset()
    tc = TestClient(app)
    kc = MockTransportKippsClient(tc, dry_run=False)
    run_setup(kc)
    run_seed(kc, SEED_CSV)
    store = InMemorySheetStore()
    orch = ThinkITOrchestrator(kc, store)
    return tc, kc, store, orch


def _parse_query(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


def _base_intake(**overrides: Any) -> dict[str, Any]:
    data = {
        "customer_phone": "+919800000001",
        "customer_name": "Asha",
        "trade": "electrician",
        "work_description": "AC not cooling",
        "area": "Majitha Road",
        "when_text": "kal subah 10 baje",
        "budget_max_inr": 500,
        "budget_flexible": False,
        "language": "hi",
    }
    data.update(overrides)
    return data


# T1: Happy path (first worker accepts -> BOOKED -> OTP start -> rating loop)
def test_t1_happy_path_and_rating_loop():
    _, kc, store, orch = _env()
    res = orch.handle_job_intake(_base_intake(), api_secret="dev-shared-secret", now=DAY_TIME)
    assert res["ok"] is True
    assert res["status"] == "DISPATCHING"
    job_code = res["job_code"]

    # Dispatch to top worker (Ravi, +919900001001)
    disp = orch.dispatch_next(job_code, now=DAY_TIME)
    assert disp["ok"] is True
    assert disp["offered_to"] == "+919900001001"

    # Worker taps accept
    acc = orch.handle_worker_response(_parse_query(disp["accept_url"]), now=DAY_TIME)
    assert acc["ok"] is True
    assert acc["action"] == "booked"
    assert store.get_job(job_code)["status"] == "BOOKED"

    # Worker is now busy in Kipps Contacts
    ravi = kc.get_contact_by_phone("+919900001001")
    assert ravi["custom_fields"]["available"] is False
    assert ravi["custom_fields"]["current_job_code"] == job_code

    # Confirmations sent to both customer and worker
    camps = [p["campaign_uuid"] for p in state.inbound_posts]
    assert "camp-booking-customer" in camps
    assert "camp-booking-worker" in camps

    # Start job with valid OTP
    start = orch.handle_start_job(job_code, acc["otp"], now=DAY_TIME)
    assert start["ok"] is True and start["status"] == "IN_PROGRESS"

    # Customer rates 5 stars -> worker becomes available again & rating updates
    rate = orch.handle_rating(job_code, 5, now=DAY_TIME)
    assert rate["ok"] is True and rate["status"] == "RATED"
    ravi_after = kc.get_contact_by_phone("+919900001001")
    assert ravi_after["custom_fields"]["available"] is True
    assert ravi_after["custom_fields"]["current_job_code"] == ""
    assert ravi_after["custom_fields"]["jobs_done"] == 32


# T2: First worker ignores (timeout) -> second accepts (Rapido fallback)
def test_t2_timeout_fallback():
    _, _, store, orch = _env()
    job_code = orch.handle_job_intake(_base_intake(), api_secret="dev-shared-secret", now=DAY_TIME)["job_code"]

    d1 = orch.dispatch_next(job_code, now=DAY_TIME)
    assert d1["offered_to"] == "+919900001001"

    # First worker does not respond -> timeout moves to second worker (+919900001002)
    d2 = orch.handle_offer_timeout(job_code, "+919900001001", now=DAY_TIME)
    assert d2["ok"] is True
    assert d2["offered_to"] == "+919900001002"

    acc = orch.handle_worker_response(_parse_query(d2["accept_url"]), now=DAY_TIME)
    assert acc["ok"] is True
    assert store.get_job(job_code)["booked_worker_phone"] == "+919900001002"


# T3: First declines -> immediate next worker offered
def test_t3_decline_immediate_next():
    _, _, _, orch = _env()
    job_code = orch.handle_job_intake(_base_intake(), api_secret="dev-shared-secret", now=DAY_TIME)["job_code"]
    d1 = orch.dispatch_next(job_code, now=DAY_TIME)

    dec = orch.handle_worker_response(_parse_query(d1["decline_url"]), now=DAY_TIME)
    assert dec["ok"] is True
    assert dec["action"] == "declined"
    assert dec["next"]["offered_to"] == "+919900001002"


# T4: All workers decline -> NO_WORKER + customer notification + ops alert
def test_t4_all_decline_no_worker():
    _, _, store, orch = _env()
    job_code = orch.handle_job_intake(_base_intake(), api_secret="dev-shared-secret", now=DAY_TIME)["job_code"]

    cur = orch.dispatch_next(job_code, now=DAY_TIME)
    while cur.get("status") == "OFFERED":
        resp = orch.handle_worker_response(_parse_query(cur["decline_url"]), now=DAY_TIME)
        cur = resp["next"]

    assert store.get_job(job_code)["status"] == "NO_WORKER"
    camps = [p["campaign_uuid"] for p in state.inbound_posts]
    assert "camp-no-worker" in camps
    assert "camp-ops-alert" in camps


# T5: Two simultaneous accepts -> atomic CAS -> exactly one booking
def test_t5_simultaneous_accept_no_double_booking():
    _, _, store, orch = _env()
    job_code = orch.handle_job_intake(_base_intake(), api_secret="dev-shared-secret", now=DAY_TIME)["job_code"]
    d1 = orch.dispatch_next(job_code, now=DAY_TIME)
    params = _parse_query(d1["accept_url"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(orch.handle_worker_response, params, DAY_TIME)
        f2 = pool.submit(orch.handle_worker_response, params, DAY_TIME)
        results = [f1.result(), f2.result()]

    oks = [r for r in results if r["ok"]]
    fails = [r for r in results if not r["ok"]]
    assert len(oks) == 1
    assert len(fails) == 1
    assert fails[0]["code"] == 409
    assert store.get_job(job_code)["status"] == "BOOKED"


# T6: Off-hours job -> QUEUED -> released at 09:00 IST
def test_t6_off_hours_queued_and_released():
    _, _, store, orch = _env()
    res = orch.handle_job_intake(_base_intake(), api_secret="dev-shared-secret", now=NIGHT_TIME)
    assert res["ok"] is True
    assert res["status"] == "QUEUED"
    assert len(state.inbound_posts) == 0  # never posts during off-hours

    released = orch.release_queued_jobs(now=MORNING_TIME)
    assert len(released) == 1
    assert released[0]["status"] == "OFFERED"
    assert store.get_job(res["job_code"])["status"] == "OFFERED"


# T7: Paused campaign / 402 insufficient credits -> alert, no silent drop
def test_t7_paused_campaign_and_402_escalate():
    tc, _, store, orch = _env()
    tc.post("/_mock/faults", json={"pause_campaign": {"uuid": "camp-job-offer", "reason": "credits"}})

    job_code = orch.handle_job_intake(_base_intake(), api_secret="dev-shared-secret", now=DAY_TIME)["job_code"]
    disp = orch.dispatch_next(job_code, now=DAY_TIME)
    assert disp["status"] == "ESCALATED"
    assert len(state.dropped_leads) == 0  # blocked before posting, not silently dropped
    assert store.get_job(job_code)["status"] == "ESCALATED"


# T8: Safety keyword -> immediate ESCALATED + URGENT ops alert
def test_t8_safety_keyword_escalation():
    _, _, store, orch = _env()
    res = orch.handle_job_intake(
        _base_intake(work_description="bijli ka jhatka laga switch board se"),
        api_secret="dev-shared-secret",
        now=DAY_TIME,
    )
    assert res["ok"] is False
    assert res["escalated"] is True
    assert res["reason"] == "safety_risk"
    assert "112" in res["reply_hint"]
    assert store.get_job(res["job_code"])["status"] == "ESCALATED"
    assert any(p["campaign_uuid"] == "camp-ops-alert" for p in state.inbound_posts)


# T9: Budget too low -> ok:false, reason:budget_low, typical_min
def test_t9_budget_too_low():
    _, _, _, orch = _env()
    res = orch.handle_job_intake(
        _base_intake(budget_max_inr=120),
        api_secret="dev-shared-secret",
        now=DAY_TIME,
    )
    assert res["ok"] is False
    assert res["reason"] == "budget_low"
    assert res["typical_min"] == 200


# T10: Wrong OTP x3 -> escalation
def test_t10_wrong_otp_three_times_escalates():
    _, _, store, orch = _env()
    job_code = orch.handle_job_intake(_base_intake(), api_secret="dev-shared-secret", now=DAY_TIME)["job_code"]
    d1 = orch.dispatch_next(job_code, now=DAY_TIME)
    acc = orch.handle_worker_response(_parse_query(d1["accept_url"]), now=DAY_TIME)
    bad_otp = "0000" if acc["otp"] != "0000" else "9999"

    assert orch.handle_start_job(job_code, bad_otp, now=DAY_TIME)["escalated"] is False
    assert orch.handle_start_job(job_code, bad_otp, now=DAY_TIME)["escalated"] is False
    third = orch.handle_start_job(job_code, bad_otp, now=DAY_TIME)
    assert third["ok"] is False and third["escalated"] is True
    assert store.get_job(job_code)["status"] == "ESCALATED"


# T11: Duplicate intake within 10 minutes -> returns same job_code
def test_t11_duplicate_intake_idempotent():
    _, _, store, orch = _env()
    r1 = orch.handle_job_intake(_base_intake(), api_secret="dev-shared-secret", now=DAY_TIME)
    r2 = orch.handle_job_intake(_base_intake(), api_secret="dev-shared-secret", now=DAY_TIME)
    assert r1["ok"] is True and r2["ok"] is True
    assert r1["job_code"] == r2["job_code"]
    assert r2["duplicate"] is True
    assert len(store.list_jobs()) == 1
