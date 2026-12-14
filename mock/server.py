"""FastAPI Mock Kipps.AI Server implementing §10.3 endpoints + fault toggles (§11).

Run locally:
    uvicorn mock.server:app --host 127.0.0.1 --port 8001 --reload
"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from lib.normalize import normalize_phone

DEFAULT_CAMPAIGNS: dict[str, str] = {
    "wf_job_offer": "camp-job-offer",
    "wf_booking_customer": "camp-booking-customer",
    "wf_booking_worker": "camp-booking-worker",
    "wf_reminder": "camp-reminder",
    "wf_no_worker": "camp-no-worker",
    "wf_rate": "camp-rate",
    "wf_ops_alert": "camp-ops-alert",
    "wf_worker_welcome": "camp-worker-welcome",
}

STANDARD_CONTACT_COLS = {"phone_number", "first_name", "last_name", "email", "tags", "source"}


class MockKippsState:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.org = {
            "id": "org-thinkit-mock",
            "name": "ThinkIT Hackathon (Mock)",
            "plan_name": "Scale",
            "available_credits": 1000,
            "whatsapp_addon": True,
            "whatsapp_integration_allowed": True,
            "timezone": "Asia/Kolkata",
        }
        self.whatsapp_users = [
            {
                "id": "wa-1",
                "phone_number": "+919000099999",
                "display_name": "ThinkIT",
                "status": "LIVE",
            }
        ]
        self.tags: dict[str, dict[str, Any]] = {}
        self.custom_fields: dict[str, dict[str, Any]] = {}
        self.contacts_by_phone: dict[str, dict[str, Any]] = {}
        self.contacts_by_id: dict[str, dict[str, Any]] = {}
        self.campaigns: dict[str, dict[str, Any]] = {
            cid: {
                "uuid": cid,
                "name": name,
                "status": "ACTIVE",
                "paused_reason": None,
            }
            for name, cid in DEFAULT_CAMPAIGNS.items()
        }
        self.inbound_posts: list[dict[str, Any]] = []
        self.dropped_leads: list[dict[str, Any]] = []
        self.whatsapp_status: dict[str, list[dict[str, Any]]] = {}
        self.leads: dict[str, dict[str, Any]] = {}
        self.faults: dict[str, Any] = {
            "force_402": False,
            "force_429_count": 0,
            "failed_phones": [],
        }


state = MockKippsState()
app = FastAPI(title="Mock Kipps.AI API", version="1.0.0")


def _require_auth(authorization: str | None) -> None:
    if not authorization or not authorization.startswith("Api-Key ") or not authorization[8:].strip():
        raise HTTPException(status_code=401, detail="Invalid or missing Api-Key")


def _check_global_faults() -> None:
    if state.faults.get("force_429_count", 0) > 0:
        state.faults["force_429_count"] -= 1
        raise HTTPException(status_code=429, detail="Rate limit exceeded (mock)")
    if state.faults.get("force_402") or state.org["available_credits"] <= 0:
        raise HTTPException(status_code=402, detail="Insufficient credits (mock)")


def _coerce_value(val: Any) -> Any:
    if isinstance(val, str):
        low = val.strip().lower()
        if low == "true":
            return True
        if low == "false":
            return False
        try:
            if "." in val:
                return float(val)
            return int(val)
        except ValueError:
            return val
    return val


def _upsert_contact(data: dict[str, Any]) -> dict[str, Any]:
    raw_phone = data.get("phone_number") or data.get("phone")
    if not raw_phone:
        raise HTTPException(status_code=400, detail="phone_number is required")
    phone = normalize_phone(str(raw_phone))

    existing = state.contacts_by_phone.get(phone)
    if existing:
        for k in ("first_name", "last_name", "email", "source"):
            if k in data and data[k] not in (None, ""):
                existing[k] = data[k]
        if "tags" in data and data["tags"] is not None:
            new_tags = data["tags"] if isinstance(data["tags"], list) else [t.strip() for t in str(data["tags"]).split(",") if t.strip()]
            merged = list(dict.fromkeys(existing["tags"] + new_tags))
            existing["tags"] = merged
        if "custom_fields" in data and isinstance(data["custom_fields"], dict):
            existing["custom_fields"].update(data["custom_fields"])
        return existing

    cid = str(uuid.uuid4())
    tags_raw = data.get("tags") or []
    tags = tags_raw if isinstance(tags_raw, list) else [t.strip() for t in str(tags_raw).split(",") if t.strip()]
    contact = {
        "id": cid,
        "phone_number": phone,
        "first_name": data.get("first_name", ""),
        "last_name": data.get("last_name", ""),
        "email": data.get("email", ""),
        "source": data.get("source", "API"),
        "tags": tags,
        "custom_fields": dict(data.get("custom_fields") or {}),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    state.contacts_by_phone[phone] = contact
    state.contacts_by_id[cid] = contact
    return contact


def _match_filter(contact: dict[str, Any], flt: dict[str, Any]) -> bool:
    field = flt.get("field", "")
    op = flt.get("operator", "equals")
    target = str(flt.get("value", "")).lower()

    if field.startswith("custom_"):
        cf_key = field[len("custom_") :]
        val = contact.get("custom_fields", {}).get(cf_key, "")
    else:
        val = contact.get(field, contact.get("custom_fields", {}).get(field, ""))
    val_str = str(val).lower()

    if op == "equals":
        return val_str == target
    if op == "not_equals":
        return val_str != target
    if op == "contains":
        return target in val_str
    if op == "not_contains":
        return target not in val_str
    if op == "starts_with":
        return val_str.startswith(target)
    if op == "ends_with":
        return val_str.endswith(target)
    return True


# --- Tenant & Integrations ---
@app.get("/tenant/organizations/")
def get_organizations(authorization: str | None = Header(default=None)) -> list[dict[str, Any]]:
    _require_auth(authorization)
    return [state.org]


@app.get("/integrations/whatsapp-user/")
def get_whatsapp_users(authorization: str | None = Header(default=None)) -> list[dict[str, Any]]:
    _require_auth(authorization)
    return state.whatsapp_users


# --- Tags & Custom Fields ---
@app.post("/api/v1/contacts/tags/")
def create_tag(payload: dict[str, Any], authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _require_auth(authorization)
    name = str(payload.get("name", "")).strip()
    if not name:
        raise HTTPException(status_code=400, detail="Tag name required")
    if name not in state.tags:
        state.tags[name] = {"id": str(uuid.uuid4()), "name": name}
    return state.tags[name]


@app.post("/api/v1/contacts/custom-fields/")
def create_custom_field(payload: dict[str, Any], authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _require_auth(authorization)
    name = str(payload.get("name", "")).strip()
    if not name:
        raise HTTPException(status_code=400, detail="Custom field name required")
    if name not in state.custom_fields:
        state.custom_fields[name] = {
            "id": str(uuid.uuid4()),
            "name": name,
            "type": payload.get("type", "text"),
            "options": payload.get("options", []),
        }
    return state.custom_fields[name]


# --- Contacts ---
@app.post("/api/v1/contacts/contacts/bulk_upload_text/")
def bulk_upload_text(payload: dict[str, Any], authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _require_auth(authorization)
    csv_text = payload.get("csv_text", "")
    if not csv_text.strip():
        raise HTTPException(status_code=400, detail="csv_text required")

    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    created = 0
    for row in reader:
        cf = {}
        base: dict[str, Any] = {}
        for k, v in row.items():
            if k is None:
                continue
            key = k.strip()
            val = v.strip() if isinstance(v, str) else v
            if key in STANDARD_CONTACT_COLS:
                base[key] = val
            else:
                cf[key] = _coerce_value(val)
        base["custom_fields"] = cf
        base.setdefault("source", "BULK_CSV")
        _upsert_contact(base)
        created += 1

    return {"status": "ok", "uploaded": created}


@app.post("/api/v1/contacts/contacts/")
def upsert_contact_endpoint(payload: dict[str, Any], authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _require_auth(authorization)
    return _upsert_contact(payload)


@app.patch("/api/v1/contacts/contacts/{contact_id}/")
def patch_contact(
    contact_id: str,
    payload: dict[str, Any],
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    _require_auth(authorization)
    contact = state.contacts_by_id.get(contact_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    for k in ("first_name", "last_name", "email", "source"):
        if k in payload:
            contact[k] = payload[k]
    if "tags" in payload and isinstance(payload["tags"], list):
        contact["tags"] = payload["tags"]
    if "custom_fields" in payload and isinstance(payload["custom_fields"], dict):
        contact["custom_fields"].update(payload["custom_fields"])
    return contact


@app.post("/api/v1/contacts/contacts/filter/")
def filter_contacts(
    payload: dict[str, Any],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=1000),
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    _require_auth(authorization)
    tags = payload.get("tags") or []
    tag_logic = str(payload.get("tag_logic", "AND")).upper()
    filters = payload.get("filters") or []
    filter_logic = str(payload.get("filter_logic", "AND")).upper()

    matched: list[dict[str, Any]] = []
    for c in state.contacts_by_phone.values():
        if tags:
            c_tags = set(c.get("tags", []))
            if tag_logic == "AND" and not all(t in c_tags for t in tags):
                continue
            if tag_logic == "OR" and not any(t in c_tags for t in tags):
                continue
        if filters:
            results = [_match_filter(c, f) for f in filters]
            if filter_logic == "AND" and not all(results):
                continue
            if filter_logic == "OR" and not any(results):
                continue
        matched.append(c)

    start = (page - 1) * page_size
    end = start + page_size
    page_items = matched[start:end]
    has_next = end < len(matched)
    return {
        "count": len(matched),
        "next": f"?page={page + 1}&page_size={page_size}" if has_next else None,
        "previous": f"?page={page - 1}&page_size={page_size}" if page > 1 else None,
        "results": page_items,
    }


@app.get("/api/v1/contacts/view-details/{phone_number}/")
def view_contact_by_phone(phone_number: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _require_auth(authorization)
    norm = normalize_phone(phone_number)
    contact = state.contacts_by_phone.get(norm)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    return contact


# --- Campaigns & Inbound Webhook ---
def _get_or_register_campaign(campaign_uuid: str) -> dict[str, Any]:
    if campaign_uuid not in state.campaigns:
        state.campaigns[campaign_uuid] = {
            "uuid": campaign_uuid,
            "name": campaign_uuid,
            "status": "ACTIVE",
            "paused_reason": None,
        }
    return state.campaigns[campaign_uuid]


@app.get("/campaign/campaigns/{campaign_uuid}/")
def get_campaign(campaign_uuid: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _require_auth(authorization)
    return _get_or_register_campaign(campaign_uuid)


@app.post("/campaign/campaigns/{campaign_uuid}/start/")
def start_campaign(campaign_uuid: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _require_auth(authorization)
    camp = _get_or_register_campaign(campaign_uuid)
    camp["status"] = "ACTIVE"
    camp["paused_reason"] = None
    return camp


@app.post("/campaign/campaigns/{campaign_uuid}/resume/")
def resume_campaign(campaign_uuid: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _require_auth(authorization)
    camp = _get_or_register_campaign(campaign_uuid)
    camp["status"] = "ACTIVE"
    camp["paused_reason"] = None
    return camp


@app.post("/campaign/webhook/{campaign_uuid}/inbound/")
async def inbound_webhook(
    campaign_uuid: str,
    request: Request,
    authorization: str | None = Header(default=None),
) -> JSONResponse:
    _require_auth(authorization)
    _check_global_faults()

    camp = _get_or_register_campaign(campaign_uuid)
    body = await request.json()
    if isinstance(body, dict) and "contacts" in body:
        items = body["contacts"]
    elif isinstance(body, list):
        items = body
    else:
        items = [body]

    # Mirror real Kipps §4.3: paused campaign silently drops the lead
    if camp["status"] != "ACTIVE":
        for item in items:
            state.dropped_leads.append(
                {
                    "campaign_uuid": campaign_uuid,
                    "paused_reason": camp.get("paused_reason"),
                    "payload": item,
                    "ts": datetime.now(timezone.utc).isoformat(),
                }
            )
        return JSONResponse(status_code=200, content={"status": "ignored", "reason": "campaign_paused"})

    lead_ids: list[str] = []
    for item in items:
        phone = normalize_phone(str(item.get("phone") or item.get("phone_number") or ""))
        if not phone:
            raise HTTPException(status_code=400, detail="phone or phone_number required")

        extra_cf = {
            k: v
            for k, v in item.items()
            if k not in ("phone", "phone_number", "first_name", "last_name", "email", "tags", "source")
        }
        contact = _upsert_contact(
            {
                "phone_number": phone,
                "first_name": item.get("first_name", ""),
                "last_name": item.get("last_name", ""),
                "custom_fields": extra_cf,
                "source": "CAMPAIGN_INBOUND",
            }
        )

        lead_id = str(uuid.uuid4())
        lead_ids.append(lead_id)
        failed_phones = {normalize_phone(p) for p in state.faults.get("failed_phones", [])}
        delivery = "FAILED" if phone in failed_phones else "DELIVERED"

        record = {
            "lead_uuid": lead_id,
            "campaign_uuid": campaign_uuid,
            "phone_number": phone,
            "contact_id": contact["id"],
            "payload": item,
            "delivery_status": delivery,
            "ts": datetime.now(timezone.utc).isoformat(),
        }
        state.inbound_posts.append(record)
        state.whatsapp_status.setdefault(campaign_uuid, []).append(
            {
                "lead_uuid": lead_id,
                "phone_number": phone,
                "status": delivery,
                "ts": record["ts"],
            }
        )
        state.leads[lead_id] = {"lead_uuid": lead_id, "status": "Contacted", "delivery_status": delivery}
        state.org["available_credits"] = max(0, state.org["available_credits"] - 1)

    return JSONResponse(status_code=200, content={"status": "accepted", "lead_ids": lead_ids})


@app.get("/campaign/whatsapp-status/{campaign_uuid}/")
def get_whatsapp_status(campaign_uuid: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _require_auth(authorization)
    return {"campaign_uuid": campaign_uuid, "results": state.whatsapp_status.get(campaign_uuid, [])}


@app.get("/campaign/leads/{lead_uuid}/workflow-status/")
def get_lead_workflow_status(lead_uuid: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _require_auth(authorization)
    lead = state.leads.get(lead_uuid)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    return lead


# --- Mock Test Control Endpoints ---
@app.post("/_mock/reset")
def mock_reset() -> dict[str, str]:
    state.reset()
    return {"status": "reset"}


@app.get("/_mock/state")
def mock_state() -> dict[str, Any]:
    return {
        "org": state.org,
        "tags": list(state.tags.keys()),
        "custom_fields": list(state.custom_fields.keys()),
        "contacts_count": len(state.contacts_by_phone),
        "campaigns": state.campaigns,
        "inbound_posts": state.inbound_posts,
        "dropped_leads": state.dropped_leads,
        "faults": state.faults,
    }


@app.post("/_mock/faults")
def mock_set_faults(payload: dict[str, Any]) -> dict[str, Any]:
    if "force_402" in payload:
        state.faults["force_402"] = bool(payload["force_402"])
    if "force_429_count" in payload:
        state.faults["force_429_count"] = int(payload["force_429_count"])
    if "failed_phones" in payload:
        state.faults["failed_phones"] = list(payload["failed_phones"])
    if "pause_campaign" in payload:
        info = payload["pause_campaign"]
        camp = _get_or_register_campaign(info["uuid"])
        camp["status"] = "PAUSED"
        camp["paused_reason"] = info.get("reason", "hours")
    return {"faults": state.faults, "campaigns": state.campaigns}
