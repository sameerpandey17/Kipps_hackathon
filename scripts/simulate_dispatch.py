"""Local zero-credit M4 dispatch simulator (rehearses §14 demo flow against FastAPI /mock).

Usage:
    python -m scripts.simulate_dispatch
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from lib.time_utils import IST
from lib.workflows import InMemorySheetStore, ThinkITOrchestrator
from mock.server import app, state
from scripts.seed_workers import run_seed
from scripts.setup_kipps import run_setup
from tests.test_scenarios import MockTransportKippsClient

SEED_CSV = Path(__file__).resolve().parent.parent / "data" / "seed.csv"


def main() -> None:
    state.reset()
    tc = TestClient(app)
    kc = MockTransportKippsClient(tc, dry_run=False)
    run_setup(kc)
    run_seed(kc, SEED_CSV)

    store = InMemorySheetStore()
    orch = ThinkITOrchestrator(kc, store)
    now = datetime(2026, 12, 15, 11, 0, tzinfo=IST)

    print("=== ThinkIT M4 Dispatch Simulation (Mock Kipps) ===")
    intake = orch.handle_job_intake(
        {
            "customer_phone": "+919800000001",
            "customer_name": "Asha",
            "trade": "electrician",
            "work_description": "AC thanda nahi kar raha",
            "area": "Majitha Road",
            "when_text": "kal subah 10 baje",
            "budget_max_inr": 500,
            "language": "hi",
        },
        api_secret="dev-shared-secret",
        now=now,
    )
    job_code = intake["job_code"]
    print(f"1. Intake OK -> {job_code} (status={intake['status']})")

    d1 = orch.dispatch_next(job_code, now=now)
    print(f"2. Offered to worker #1: {d1['offered_to']}")

    d2 = orch.handle_offer_timeout(job_code, d1["offered_to"], now=now)
    print(f"3. Worker #1 timed out -> Rapido fallback offered to worker #2: {d2['offered_to']}")

    q = {k: v[0] for k, v in parse_qs(urlparse(d2["accept_url"]).query).items()}
    acc = orch.handle_worker_response(q, now=now)
    print(f"4. Worker #2 accepted -> BOOKED (OTP={acc['otp']})")

    orch.handle_start_job(job_code, acc["otp"], now=now)
    rate = orch.handle_rating(job_code, 5, now=now)
    print(f"5. Started with OTP & rated 5/5 -> worker new rating={rate['new_rating']}")

    print("\n--- Events Log ---")
    for ev in store.events:
        print(f"  [{ev['actor']}] {ev['event']} -> {ev['detail_json']}")


if __name__ == "__main__":
    main()
