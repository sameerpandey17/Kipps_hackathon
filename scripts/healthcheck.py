"""Healthcheck script: verifies Kipps org, credits, WhatsApp status, and configured campaigns (§10.4 WF-00).

Usage:
    python -m scripts.healthcheck
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from dotenv import load_dotenv

from lib.kipps_client import KippsApiError, KippsClient

ROOT = Path(__file__).resolve().parent.parent

CAMPAIGN_ENV_KEYS = [
    "CAMPAIGN_JOB_OFFER_UUID",
    "CAMPAIGN_BOOKING_CUSTOMER_UUID",
    "CAMPAIGN_BOOKING_WORKER_UUID",
    "CAMPAIGN_REMINDER_UUID",
    "CAMPAIGN_NO_WORKER_UUID",
    "CAMPAIGN_RATE_UUID",
    "CAMPAIGN_OPS_ALERT_UUID",
    "CAMPAIGN_WORKER_WELCOME_UUID",
]


def run_healthcheck(client: KippsClient | None = None, credit_floor: int = 100) -> dict:
    load_dotenv(ROOT / ".env")
    kc = client or KippsClient()

    report: dict = {
        "base_url": kc.base_url,
        "dry_run": kc.dry_run,
        "ok": True,
        "alerts": [],
        "org": None,
        "whatsapp_numbers": [],
        "campaigns": {},
    }

    try:
        orgs = kc.get_organizations()
        org = orgs[0] if isinstance(orgs, list) and orgs else orgs
        report["org"] = org
        credits = org.get("available_credits") if isinstance(org, dict) else None
        if credits is not None and credits < credit_floor:
            report["alerts"].append(f"Low credits: {credits} < {credit_floor}")
    except KippsApiError as exc:
        report["ok"] = False
        report["alerts"].append(f"Org check failed: {exc}")

    try:
        wa = kc.get_whatsapp_users()
        report["whatsapp_numbers"] = wa
        if isinstance(wa, list) and not any(item.get("status") == "LIVE" for item in wa):
            report["alerts"].append("No LIVE WhatsApp number found")
    except KippsApiError as exc:
        report["alerts"].append(f"WhatsApp status check failed: {exc}")

    for env_key in CAMPAIGN_ENV_KEYS:
        cuuid = os.getenv(env_key, "").strip()
        if not cuuid:
            continue
        try:
            camp = kc.get_campaign(cuuid)
            report["campaigns"][env_key] = camp
            if camp.get("status") != "ACTIVE":
                reason = camp.get("paused_reason")
                report["alerts"].append(f"Campaign {env_key} ({cuuid}) is {camp.get('status')} (reason={reason})")
        except KippsApiError as exc:
            report["ok"] = False
            report["alerts"].append(f"Campaign {env_key} check failed: {exc}")

    return report


if __name__ == "__main__":
    out = run_healthcheck()
    print(json.dumps(out, indent=2))
