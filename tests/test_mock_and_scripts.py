"""Tests for the FastAPI mock Kipps server and setup/seed/healthcheck scripts (§11)."""

from pathlib import Path

from fastapi.testclient import TestClient

from lib.scoring import score_workers
from mock.server import app, state

AUTH = {"Authorization": "Api-Key mock-secret"}
SEED_CSV = Path(__file__).resolve().parent.parent / "data" / "seed.csv"


def _fresh_client() -> TestClient:
    state.reset()
    return TestClient(app)


def test_auth_required():
    client = _fresh_client()
    assert client.get("/tenant/organizations/").status_code == 401
    resp = client.get("/tenant/organizations/", headers=AUTH)
    assert resp.status_code == 200
    assert resp.json()[0]["available_credits"] == 1000


def test_setup_seed_filter_and_score():
    client = _fresh_client()

    # Tags & custom fields
    assert client.post("/api/v1/contacts/tags/", json={"name": "worker"}, headers=AUTH).status_code == 200
    assert (
        client.post(
            "/api/v1/contacts/custom-fields/",
            json={"name": "trade", "type": "single_select", "options": ["electrician", "plumber"]},
            headers=AUTH,
        ).status_code
        == 200
    )

    # Bulk seed workers from data/seed.csv
    csv_text = SEED_CSV.read_text(encoding="utf-8")
    r_seed = client.post("/api/v1/contacts/contacts/bulk_upload_text/", json={"csv_text": csv_text}, headers=AUTH)
    assert r_seed.status_code == 200
    assert r_seed.json()["uploaded"] == 8

    # Filter electricians with AND tag logic
    r_flt = client.post(
        "/api/v1/contacts/contacts/filter/?page=1&page_size=100",
        json={"tags": ["worker", "electrician"], "tag_logic": "AND", "filters": []},
        headers=AUTH,
    )
    assert r_flt.status_code == 200
    workers = r_flt.json()["results"]
    assert len(workers) == 4

    # Score against Majitha Road AC job (budget 500)
    ranked = score_workers(
        workers,
        {"trade": "electrician", "area": "majitha_road", "budget_max_inr": 500, "urgency": "scheduled"},
    )
    # Manjit (+919900001004) has available=false so only 3 eligible; Ravi is primary_area=majitha_road
    assert len(ranked["candidates"]) == 3
    assert ranked["candidates"][0]["phone_number"] == "+919900001001"


def test_inbound_webhook_and_fault_injection():
    client = _fresh_client()

    # 1. Normal send updates contact custom fields & decrements credits
    r1 = client.post(
        "/campaign/webhook/camp-job-offer/inbound/",
        json={
            "phone": "+919900001001",
            "phone_number": "+919900001001",
            "offer_job_code": "J-20261214-0001",
            "offer_summary": "Electrician, Majitha Road",
        },
        headers=AUTH,
    )
    assert r1.status_code == 200
    assert r1.json()["status"] == "accepted"

    c = client.get("/api/v1/contacts/view-details/%2B919900001001/", headers=AUTH).json()
    assert c["custom_fields"]["offer_job_code"] == "J-20261214-0001"

    # 2. Paused campaign drops the lead silently (mirrors Kipps §4.3)
    client.post("/_mock/faults", json={"pause_campaign": {"uuid": "camp-job-offer", "reason": "hours"}})
    r_paused = client.post(
        "/campaign/webhook/camp-job-offer/inbound/",
        json={"phone": "+919900001002", "phone_number": "+919900001002"},
        headers=AUTH,
    )
    assert r_paused.status_code == 200
    assert r_paused.json()["reason"] == "campaign_paused"
    assert len(client.get("/_mock/state").json()["dropped_leads"]) == 1

    # Resume campaign
    client.post("/campaign/campaigns/camp-job-offer/resume/", headers=AUTH)

    # 3. Failed delivery phone shows up in whatsapp-status
    client.post("/_mock/faults", json={"failed_phones": ["+919900001003"]})
    client.post(
        "/campaign/webhook/camp-job-offer/inbound/",
        json={"phone": "+919900001003", "phone_number": "+919900001003"},
        headers=AUTH,
    )
    ws = client.get("/campaign/whatsapp-status/camp-job-offer/", headers=AUTH).json()["results"]
    assert any(item["phone_number"] == "+919900001003" and item["status"] == "FAILED" for item in ws)

    # 4. 429 and 402 faults
    client.post("/_mock/faults", json={"force_429_count": 1})
    assert (
        client.post(
            "/campaign/webhook/camp-job-offer/inbound/",
            json={"phone": "+919900001001"},
            headers=AUTH,
        ).status_code
        == 429
    )

    client.post("/_mock/faults", json={"force_402": True})
    assert (
        client.post(
            "/campaign/webhook/camp-job-offer/inbound/",
            json={"phone": "+919900001001"},
            headers=AUTH,
        ).status_code
        == 402
    )
