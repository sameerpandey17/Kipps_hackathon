"""Create ThinkIT tags and custom fields in Kipps Contacts (§6.1, §10.3).

Usage:
    python -m scripts.setup_kipps
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from dotenv import load_dotenv

from lib.kipps_client import KippsApiError, KippsClient

ROOT = Path(__file__).resolve().parent.parent
AREAS_FILE = ROOT / "data" / "areas.json"

TAGS = ["worker", "customer", "electrician", "plumber"]


def build_custom_fields() -> list[dict]:
    with AREAS_FILE.open("r", encoding="utf-8") as fh:
        area_keys = list(json.load(fh)["areas"].keys())

    return [
        {"name": "trade", "type": "single_select", "options": ["electrician", "plumber"]},
        {"name": "primary_area", "type": "single_select", "options": area_keys},
        {"name": "service_areas", "type": "text"},
        {"name": "available", "type": "boolean"},
        {"name": "rating", "type": "number"},
        {"name": "rating_count", "type": "number"},
        {"name": "jobs_done", "type": "number"},
        {"name": "min_charge_inr", "type": "number"},
        {"name": "response_rate", "type": "number"},
        {"name": "languages", "type": "text"},
        {"name": "current_job_code", "type": "text"},
        {"name": "offer_job_code", "type": "text"},
        {"name": "offer_summary", "type": "text"},
        {"name": "offer_accept_url", "type": "text"},
        {"name": "offer_decline_url", "type": "text"},
        {"name": "msg_p1", "type": "text"},
        {"name": "msg_p2", "type": "text"},
        {"name": "msg_p3", "type": "text"},
        {"name": "preferred_language", "type": "single_select", "options": ["en", "hi", "pa"]},
        {"name": "last_job_code", "type": "text"},
    ]


def run_setup(client: KippsClient | None = None) -> dict:
    load_dotenv(ROOT / ".env")
    kc = client or KippsClient()

    created_tags = []
    for tag in TAGS:
        try:
            kc.create_tag(tag)
            created_tags.append(tag)
        except KippsApiError as exc:
            print(f"[WARN] Tag '{tag}' skipped/failed: {exc}", file=sys.stderr)

    created_fields = []
    for field in build_custom_fields():
        try:
            kc.create_custom_field(field["name"], field["type"], field.get("options"))
            created_fields.append(field["name"])
        except KippsApiError as exc:
            print(f"[WARN] Field '{field['name']}' skipped/failed: {exc}", file=sys.stderr)

    return {"tags": created_tags, "custom_fields": created_fields}


if __name__ == "__main__":
    result = run_setup()
    print(f"Setup complete: {len(result['tags'])} tags, {len(result['custom_fields'])} custom fields.")
