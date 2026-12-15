"""Dedicated M4 (Dispatch + Timeouts + Escalation) edge-case and n8n workflow validation tests."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from lib.time_utils import IST
from lib.workflows import InMemorySheetStore, ThinkITOrchestrator
from mock.server import app, state
from scripts.seed_workers import run_seed
from scripts.setup_kipps import run_setup
from tests.test_scenarios import MockTransportKippsClient

ROOT = Path(__file__).resolve().parent.parent
SEED_CSV = ROOT / "data" / "seed.csv"
N8N_DIR = ROOT / "n8n"
DAY_TIME = datetime(2026, 12, 15, 11, 0, tzinfo=IST)


def _setup(config_overrides: dict[str, Any] | None = None):
    state.reset()
    tc = TestClient(app)
    kc = MockTransportKippsClient(tc, dry_run=False)
    run_setup(kc)
    run_seed(kc, SEED_CSV)
    store = InMemorySheetStore(config=config_overrides)
    orch = ThinkITOrchestrator(kc, store)
    return tc, kc, store, orch


def _intake(orch: ThinkITOrchestrator) -> str:
    res = orch.handle_job_intake(
        {
            "customer_phone": "+919800000001",
            "customer_name": "Asha",
            "trade": "electrician",
            "work_description": "AC not cooling",
            "area": "Majitha Road",
            "when_text": "today 4pm",
            "budget_max_inr": 500,
            "language": "hi",
        },
        api_secret="dev-shared-secret",
        now=DAY_TIME,
    )
    assert res["ok"] is True
    return res["job_code"]


def test_f12_delivery_failed_skips_immediately_to_next_worker():
    tc, _, store, orch = _setup()
    # Top worker (+919900001001) has invalid/non-WhatsApp number -> FAILED delivery
    tc.post("/_mock/faults", json={"failed_phones": ["+919900001001"]})

    job_code = _intake(orch)
    disp = orch.dispatch_next(job_code, now=DAY_TIME)

    # Should skip #1 immediately and offer directly to #2 (+919900001002)
    assert disp["ok"] is True
    assert disp["offered_to"] == "+919900001002"
    events = [e["event"] for e in store.events if e["job_code"] == job_code]
    assert "offer_delivery_failed" in events


def test_max_attempts_cap_escalates_to_no_worker():
    _, _, store, orch = _setup({"MAX_ATTEMPTS": 2})
    job_code = _intake(orch)

    d1 = orch.dispatch_next(job_code, now=DAY_TIME)
    assert d1["offered_to"] == "+919900001001"
    d2 = orch.handle_offer_timeout(job_code, "+919900001001", now=DAY_TIME)
    assert d2["offered_to"] == "+919900001002"

    # Third worker (+919900001003) exists, but MAX_ATTEMPTS=2 stops dispatch & escalates
    d3 = orch.handle_offer_timeout(job_code, "+919900001002", now=DAY_TIME)
    assert d3["status"] == "NO_WORKER"
    assert store.get_job(job_code)["status"] == "NO_WORKER"
    assert "2 attempts" in store.get_job(job_code)["escalation_reason"]


def test_timeout_decrements_response_rate_and_stale_timeout_is_noop():
    _, kc, store, orch = _setup()
    job_code = _intake(orch)

    d1 = orch.dispatch_next(job_code, now=DAY_TIME)
    before_rr = kc.get_contact_by_phone("+919900001001")["custom_fields"]["response_rate"]

    # Worker #1 times out -> response_rate drops by 0.05
    d2 = orch.handle_offer_timeout(job_code, "+919900001001", now=DAY_TIME)
    after_rr = kc.get_contact_by_phone("+919900001001")["custom_fields"]["response_rate"]
    assert round(before_rr - after_rr, 2) == 0.05

    # Worker #2 accepts
    q = {k: v[0] for k, v in parse_qs(urlparse(d2["accept_url"]).query).items()}
    assert orch.handle_worker_response(q, now=DAY_TIME)["ok"] is True

    # Stale timeout fires for worker #2 after booking -> safe noop
    stale = orch.handle_offer_timeout(job_code, "+919900001002", now=DAY_TIME)
    assert stale["action"] == "noop"
    assert store.get_job(job_code)["status"] == "BOOKED"


def test_402_insufficient_credits_mid_dispatch_escalates():
    tc, _, store, orch = _setup()
    job_code = _intake(orch)
    tc.post("/_mock/faults", json={"force_402": True})

    disp = orch.dispatch_next(job_code, now=DAY_TIME)
    assert disp["status"] == "ESCALATED"
    assert "402" in store.get_job(job_code)["escalation_reason"]


def test_n8n_workflow_jsons_valid_and_connected():
    files = sorted(N8N_DIR.glob("WF-*.json"))
    assert len(files) >= 5  # WF-00, WF-01, WF-02, WF-03, WF-10
    for f in files:
        wf = json.loads(f.read_text(encoding="utf-8"))
        assert wf["settings"]["timezone"] == "Asia/Kolkata", f"{f.name} missing IST timezone"
        node_names = {n["name"] for n in wf["nodes"]}
        for src, outputs in wf.get("connections", {}).items():
            assert src in node_names, f"{f.name}: unknown source node {src}"
            for branch in outputs.get("main", []):
                for edge in branch:
                    assert edge["node"] in node_names, f"{f.name}: unknown target node {edge['node']}"
