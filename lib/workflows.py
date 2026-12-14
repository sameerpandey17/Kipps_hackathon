"""In-memory / Sheet-compatible Job & Event store and core ThinkIT workflow engine (M2 + M3).

Pure Python standard library so every handler maps 1-to-1 to n8n Python Code nodes
and runs deterministically in automated scenario tests (T1–T11) against /mock.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta
from typing import Any

from lib.kipps_client import KippsApiError, KippsClient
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
from lib.time_utils import is_in_send_window, now_ist, parse_when


class InMemorySheetStore:
    """Thread-safe stand-in for the Google Sheet tabs: Jobs, Events, Config (§6.2)."""

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self._lock = threading.Lock()
        self.jobs: dict[str, dict[str, Any]] = {}
        self.events: list[dict[str, Any]] = []
        self.seq: int = 0
        self.config: dict[str, Any] = {
            "OFFER_TIMEOUT_SECONDS": 180,
            "MAX_ATTEMPTS": 5,
            "SEND_WINDOW_START": "09:00",
            "SEND_WINDOW_END": "20:00",
            "OTP_MAX_TRIES": 3,
            "LINK_TTL_MINUTES": 30,
            "FORCE_DISPATCH_HOURS": False,
            "COORDINATOR_PHONE": "+919000000000",
            "N8N_BASE_URL": "https://thinkit.n8n.cloud",
            "LINK_SIGNING_SECRET": "dev-link-secret",
            "SHARED_SECRET": "dev-shared-secret",
            "CAMPAIGN_JOB_OFFER_UUID": "camp-job-offer",
            "CAMPAIGN_BOOKING_CUSTOMER_UUID": "camp-booking-customer",
            "CAMPAIGN_BOOKING_WORKER_UUID": "camp-booking-worker",
            "CAMPAIGN_REMINDER_UUID": "camp-reminder",
            "CAMPAIGN_NO_WORKER_UUID": "camp-no-worker",
            "CAMPAIGN_RATE_UUID": "camp-rate",
            "CAMPAIGN_OPS_ALERT_UUID": "camp-ops-alert",
            "CAMPAIGN_WORKER_WELCOME_UUID": "camp-worker-welcome",
            **(config or {}),
        }

    def next_sequence(self) -> int:
        with self._lock:
            self.seq += 1
            return self.seq

    def list_jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(j) for j in self.jobs.values()]

    def get_job(self, job_code: str) -> dict[str, Any] | None:
        with self._lock:
            j = self.jobs.get(job_code)
            return dict(j) if j else None

    def create_job(self, job: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            job = dict(job)
            job["version"] = 1
            self.jobs[job["job_code"]] = job
            return dict(job)

    def update_job_cas(
        self,
        job_code: str,
        expected_version: int,
        updates: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Version-checked atomic compare-and-swap update (prevents double-booking in T5)."""
        with self._lock:
            current = self.jobs.get(job_code)
            if not current or current.get("version") != expected_version:
                return None
            updated = dict(current)
            updated.update(updates)
            updated["version"] = expected_version + 1
            self.jobs[job_code] = updated
            return dict(updated)

    def log_event(
        self,
        job_code: str,
        actor: str,
        event: str,
        detail: dict[str, Any] | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        entry = {
            "ts": now_ist(now).isoformat(),
            "job_code": job_code,
            "actor": actor,
            "event": event,
            "detail_json": json.dumps(detail or {}, ensure_ascii=False),
        }
        with self._lock:
            self.events.append(entry)
        return entry


class ThinkITOrchestrator:
    """Implements WF-01 through WF-10 core business logic."""

    def __init__(self, kipps: KippsClient, store: InMemorySheetStore) -> None:
        self.kipps = kipps
        self.store = store

    def _cfg(self, key: str, default: Any = None) -> Any:
        return self.store.config.get(key, default)

    def _fetch_workers_for_trade(self, trade: str) -> list[dict[str, Any]]:
        """Fetch workers with tag AND filter (fallback: filter by 'worker' and check trade in code)."""
        workers = self.kipps.filter_contacts(tags=["worker", trade], tag_logic="AND")
        if not workers:
            workers = self.kipps.filter_contacts(tags=["worker"], tag_logic="AND")
        return workers

    def _safe_send_campaign(
        self,
        campaign_env: str,
        phone: str,
        fields: dict[str, Any],
        job_code: str,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Check campaign state before posting so paused campaigns never silently drop leads (T7)."""
        cuuid = str(self._cfg(campaign_env, ""))
        if not cuuid:
            return {"ok": False, "error": f"Missing campaign UUID for {campaign_env}"}

        try:
            camp = self.kipps.get_campaign(cuuid)
            if camp.get("status") != "ACTIVE":
                reason = camp.get("paused_reason", "unknown")
                self.store.log_event(
                    job_code,
                    "system",
                    "campaign_paused_blocked",
                    {"campaign_env": campaign_env, "campaign_uuid": cuuid, "paused_reason": reason},
                    now=now,
                )
                return {"ok": False, "error": f"campaign_paused:{reason}", "status_code": 0}

            resp = self.kipps.trigger_inbound_campaign(cuuid, phone, fields)
            return {"ok": True, "response": resp}
        except KippsApiError as exc:
            self.store.log_event(
                job_code,
                "system",
                "kipps_send_error",
                {"campaign_env": campaign_env, "status_code": exc.status_code, "message": str(exc)},
                now=now,
            )
            return {"ok": False, "error": str(exc), "status_code": exc.status_code}

    # ------------------------------------------------------------------
    # WF-10: Escalate
    # ------------------------------------------------------------------
    def escalate(
        self,
        job_code: str,
        reason: str,
        severity: str = "HIGH",
        notify_customer_no_worker: bool = False,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        job = self.store.get_job(job_code)
        if not job:
            return {"ok": False, "error": "job_not_found"}

        target_status = "NO_WORKER" if notify_customer_no_worker else "ESCALATED"
        tr = next_status(job["status"], target_status)
        if tr["ok"]:
            self.store.update_job_cas(
                job_code,
                job["version"],
                {"status": target_status, "escalation_reason": reason},
            )
        else:
            self.store.update_job_cas(job_code, job["version"], {"escalation_reason": reason})

        self.store.log_event(
            job_code,
            "system",
            "escalated",
            {"severity": severity, "reason": reason, "status": target_status},
            now=now,
        )

        # Alert coordinator
        coord_phone = str(self._cfg("COORDINATOR_PHONE"))
        summary_line = f"{reason} — {job.get('trade')} @ {job.get('area')} ({job.get('customer_phone')})"
        self._safe_send_campaign(
            "CAMPAIGN_OPS_ALERT_UUID",
            coord_phone,
            {"msg_p1": f"{severity} {job_code}", "msg_p2": summary_line[:120]},
            job_code=job_code,
            now=now,
        )

        if notify_customer_no_worker:
            self._safe_send_campaign(
                "CAMPAIGN_NO_WORKER_UUID",
                job["customer_phone"],
                {
                    "msg_p1": f"{str(job.get('trade', '')).title()} at {job.get('area_display', job.get('area', ''))}",
                    "msg_p2": job_code,
                },
                job_code=job_code,
                now=now,
            )

        return {"ok": True, "job_code": job_code, "status": target_status, "reason": reason}

    # ------------------------------------------------------------------
    # WF-01: Job Intake (F1, F2, F3)
    # ------------------------------------------------------------------
    def handle_job_intake(
        self,
        payload: dict[str, Any],
        api_secret: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        expected_secret = self._cfg("SHARED_SECRET")
        if expected_secret and api_secret != expected_secret:
            return {"ok": False, "errors": [{"field": "auth", "message": "Invalid X-Api-Secret"}]}

        ref = now_ist(now)
        customer_phone = normalize_phone(payload.get("customer_phone"))
        if not customer_phone:
            return {
                "ok": False,
                "errors": [{"field": "customer_phone", "message": "Customer phone is required"}],
                "reply_hint": "Please confirm your 10-digit WhatsApp number.",
            }

        work_desc = str(payload.get("work_description") or "").strip()
        notes = str(payload.get("notes") or "").strip()

        # Safety check (T8)
        safety = detect_safety_risk(f"{work_desc} {notes}")
        if safety["urgent"]:
            job_code = make_job_code(self.store.next_sequence(), ref)
            self.store.create_job(
                {
                    "job_code": job_code,
                    "created_at": ref.isoformat(),
                    "status": "NEW",
                    "customer_phone": customer_phone,
                    "customer_name": payload.get("customer_name") or "",
                    "trade": str(payload.get("trade") or "unknown"),
                    "area": str(payload.get("area") or "unknown"),
                    "work_description": work_desc,
                    "language": payload.get("language") or "en",
                    "raw_intake_json": json.dumps(payload, ensure_ascii=False),
                }
            )
            self.escalate(
                job_code,
                reason=f"Safety risk detected ({safety['matched']})",
                severity="URGENT",
                now=ref,
            )
            return {
                "ok": False,
                "escalated": True,
                "job_code": job_code,
                "reason": "safety_risk",
                "reply_hint": "If there is any immediate danger, please call 112 right now. Connecting you to a human coordinator.",
            }

        errors: list[dict[str, str]] = []

        # Trade normalization
        trade_res = normalize_trade(payload.get("trade"), work_desc)
        if not trade_res["ok"]:
            errors.append(
                {
                    "field": "trade",
                    "message": "Unsupported trade. Currently we serve electricians and plumbers.",
                }
            )

        # Area normalization
        area_res = normalize_area(payload.get("area"))
        if not area_res["ok"]:
            errors.append(
                {
                    "field": "area",
                    "message": "Area not in service zone (Majitha Road, Ranjit Avenue, Lawrence Road, Court Road, Putlighar, Maqbool Road).",
                }
            )

        # Time parsing
        when_res = parse_when(payload.get("when_iso"), payload.get("when_text"), now=ref)
        if not when_res["ok"]:
            errors.append({"field": "when_iso", "message": when_res["error"] or "Invalid time"})

        # Budget sanity (min 100)
        budget_max = payload.get("budget_max_inr")
        budget_flexible = bool(payload.get("budget_flexible", False))
        if budget_max is not None and not budget_flexible:
            try:
                budget_max = int(budget_max)
                if budget_max < 100:
                    errors.append({"field": "budget_max_inr", "message": "Minimum budget is Rs 100"})
            except (TypeError, ValueError):
                errors.append({"field": "budget_max_inr", "message": "Budget must be a number"})

        if errors:
            return {
                "ok": False,
                "errors": errors,
                "reply_hint": "; ".join(e["message"] for e in errors),
            }

        # Idempotency check within 10 minutes (T11)
        dup = find_duplicate_job(
            self.store.list_jobs(),
            customer_phone,
            work_desc,
            when_res["when_iso"],
            now=ref,
            window_minutes=10,
        )
        if dup:
            self.store.log_event(dup["job_code"], "n8n", "duplicate_intake_returned", {}, now=ref)
            return {
                "ok": True,
                "duplicate": True,
                "job_code": dup["job_code"],
                "status": dup["status"],
                "reply_hint": f"Your request is already registered under {dup['job_code']}.",
            }

        # Fetch workers and run budget sanity check against available workers (T9)
        workers = self._fetch_workers_for_trade(trade_res["trade"])
        pre_rank = score_workers(
            workers,
            {
                "trade": trade_res["trade"],
                "area": area_res["area"],
                "urgency": payload.get("urgency") or when_res["urgency"],
                "budget_max_inr": budget_max,
                "budget_flexible": budget_flexible,
            },
        )
        if (
            budget_max is not None
            and not budget_flexible
            and pre_rank["lowest_min_charge"] is not None
            and budget_max < pre_rank["lowest_min_charge"]
        ):
            return {
                "ok": False,
                "reason": "budget_low",
                "typical_min": pre_rank["lowest_min_charge"],
                "errors": [
                    {
                        "field": "budget_max_inr",
                        "message": f"Typical minimum charge for {trade_res['trade']} is Rs {pre_rank['lowest_min_charge']}.",
                    }
                ],
                "reply_hint": f"Our {trade_res['trade']}s start at Rs {pre_rank['lowest_min_charge']}. Would you like to update your budget or mark it flexible?",
            }

        # Create job row
        job_code = make_job_code(self.store.next_sequence(), ref)
        in_window = is_in_send_window(
            ref,
            start=str(self._cfg("SEND_WINDOW_START", "09:00")),
            end=str(self._cfg("SEND_WINDOW_END", "20:00")),
            force=bool(self._cfg("FORCE_DISPATCH_HOURS", False)),
        )
        initial_status = "DISPATCHING" if in_window else "QUEUED"

        job = self.store.create_job(
            {
                "job_code": job_code,
                "created_at": ref.isoformat(),
                "status": initial_status,
                "customer_phone": customer_phone,
                "customer_name": str(payload.get("customer_name") or "").strip(),
                "trade": trade_res["trade"],
                "area": area_res["area"],
                "area_display": area_res["display_name"],
                "address_note": str(payload.get("address_note") or "").strip(),
                "work_description": work_desc,
                "when_iso": when_res["when_iso"],
                "when_text": str(payload.get("when_text") or "").strip(),
                "urgency": payload.get("urgency") or when_res["urgency"],
                "budget_max_inr": budget_max,
                "budget_flexible": budget_flexible,
                "language": str(payload.get("language") or "en"),
                "raw_intake_json": json.dumps(payload, ensure_ascii=False),
                "candidates_json": json.dumps(pre_rank["candidates"], ensure_ascii=False),
                "tried_json": json.dumps([]),
                "current_worker_phone": "",
                "offer_expires_at": "",
                "booked_worker_phone": "",
                "booked_at": "",
                "otp": "",
                "otp_tries": 0,
                "started_at": "",
                "completed_at": "",
                "rating": "",
                "escalation_reason": "",
            }
        )

        # Upsert customer in Kipps CMS (F3)
        self.kipps.upsert_contact(
            phone_number=customer_phone,
            first_name=job["customer_name"],
            tags=["customer"],
            custom_fields={
                "preferred_language": job["language"],
                "last_job_code": job_code,
            },
            source="WHATSAPP",
        )

        self.store.log_event(
            job_code,
            "n8n",
            "job_created",
            {
                "status": initial_status,
                "candidates_count": len(pre_rank["candidates"]),
                "top_why": [c["why"] for c in pre_rank["candidates"][:3]],
            },
            now=ref,
        )

        if not in_window:
            return {
                "ok": True,
                "job_code": job_code,
                "status": "QUEUED",
                "reply_hint": f"Job {job_code} is saved! Our dispatch hours are 9 AM to 8 PM IST, so we will contact nearby workers at 9:00 AM.",
            }

        return {
            "ok": True,
            "job_code": job_code,
            "status": "DISPATCHING",
            "reply_hint": f"Job {job_code} confirmed! Contacting the best nearby {trade_res['trade']}s now.",
        }

    # ------------------------------------------------------------------
    # WF-02: Dispatch next worker (F4, F5, F12)
    # ------------------------------------------------------------------
    def dispatch_next(self, job_code: str, now: datetime | None = None) -> dict[str, Any]:
        ref = now_ist(now)
        job = self.store.get_job(job_code)
        if not job:
            return {"ok": False, "error": "job_not_found"}

        if job["status"] not in ("DISPATCHING", "OFFERED", "QUEUED"):
            return {"ok": False, "error": f"Cannot dispatch in status {job['status']}"}

        tried: list[str] = json.loads(job.get("tried_json") or "[]")
        max_attempts = int(self._cfg("MAX_ATTEMPTS", 5))
        if len(tried) >= max_attempts:
            return self.escalate(
                job_code,
                reason=f"No worker accepted after {max_attempts} attempts",
                severity="HIGH",
                notify_customer_no_worker=True,
                now=ref,
            )

        workers = self._fetch_workers_for_trade(job["trade"])
        ranked = score_workers(
            workers,
            {
                "trade": job["trade"],
                "area": job["area"],
                "urgency": job["urgency"],
                "budget_max_inr": job["budget_max_inr"],
                "budget_flexible": job["budget_flexible"],
                "tried_phones": tried,
            },
        )
        candidates = ranked["candidates"]
        if not candidates:
            return self.escalate(
                job_code,
                reason="No eligible workers available",
                severity="HIGH",
                notify_customer_no_worker=True,
                now=ref,
            )

        target = candidates[0]
        worker_phone = target["phone_number"]
        timeout_sec = int(self._cfg("OFFER_TIMEOUT_SECONDS", 180))
        expires_at = ref + timedelta(seconds=timeout_sec)

        base_url = str(self._cfg("N8N_BASE_URL"))
        secret = str(self._cfg("LINK_SIGNING_SECRET"))
        ttl = int(self._cfg("LINK_TTL_MINUTES", 30))
        now_ts = int(ref.timestamp())

        accept_url = sign_link(
            base_url,
            "/webhook/worker-response",
            {"j": job_code, "w": worker_phone, "a": "accept"},
            secret=secret,
            ttl_minutes=ttl,
            now_ts=now_ts,
        )
        decline_url = sign_link(
            base_url,
            "/webhook/worker-response",
            {"j": job_code, "w": worker_phone, "a": "decline"},
            secret=secret,
            ttl_minutes=ttl,
            now_ts=now_ts,
        )

        summary = build_summary(job)
        send_res = self._safe_send_campaign(
            "CAMPAIGN_JOB_OFFER_UUID",
            worker_phone,
            {
                "first_name": target["name"].split()[0],
                "offer_job_code": job_code,
                "offer_summary": summary,
                "offer_accept_url": accept_url,
                "offer_decline_url": decline_url,
            },
            job_code=job_code,
            now=ref,
        )

        if not send_res["ok"]:
            # Alert coordinator on 402 or paused campaign (T7) instead of silent drop
            if send_res.get("status_code") == 402 or str(send_res.get("error", "")).startswith("campaign_paused"):
                return self.escalate(
                    job_code,
                    reason=f"Outbound send blocked: {send_res['error']}",
                    severity="URGENT",
                    now=ref,
                )
            # Mark unreachable and try next
            tried.append(worker_phone)
            self.store.update_job_cas(job_code, job["version"], {"tried_json": json.dumps(tried)})
            return self.dispatch_next(job_code, now=ref)

        # Delivery-aware check (F12): if delivery immediately FAILED in mock/Kipps, skip to next
        if not self.kipps.dry_run:
            try:
                ws = self.kipps.get_whatsapp_status(str(self._cfg("CAMPAIGN_JOB_OFFER_UUID")))
                statuses = ws.get("results", []) if isinstance(ws, dict) else []
                latest = [s for s in statuses if s.get("phone_number") == worker_phone]
                if latest and latest[-1].get("status") == "FAILED":
                    tried.append(worker_phone)
                    self.store.log_event(
                        job_code,
                        "system",
                        "offer_delivery_failed",
                        {"worker_phone": worker_phone},
                        now=ref,
                    )
                    self.store.update_job_cas(job_code, job["version"], {"tried_json": json.dumps(tried)})
                    return self.dispatch_next(job_code, now=ref)
            except KippsApiError:
                pass

        tried.append(worker_phone)
        updated = self.store.update_job_cas(
            job_code,
            job["version"],
            {
                "status": "OFFERED",
                "candidates_json": json.dumps(candidates, ensure_ascii=False),
                "tried_json": json.dumps(tried),
                "current_worker_phone": worker_phone,
                "offer_expires_at": expires_at.isoformat(),
            },
        )
        self.store.log_event(
            job_code,
            "n8n",
            "offer_sent",
            {"worker_phone": worker_phone, "why": target["why"], "expires_at": expires_at.isoformat()},
            now=ref,
        )
        return {
            "ok": True,
            "job_code": job_code,
            "status": updated["status"] if updated else "OFFERED",
            "offered_to": worker_phone,
            "accept_url": accept_url,
            "decline_url": decline_url,
        }

    # ------------------------------------------------------------------
    # WF-02 Timeout Check (T2)
    # ------------------------------------------------------------------
    def handle_offer_timeout(self, job_code: str, expected_worker: str, now: datetime | None = None) -> dict[str, Any]:
        ref = now_ist(now)
        job = self.store.get_job(job_code)
        if not job or job["status"] != "OFFERED" or job["current_worker_phone"] != expected_worker:
            return {"ok": True, "action": "noop", "status": job["status"] if job else "missing"}

        self.store.log_event(
            job_code,
            "system",
            "offer_timed_out",
            {"worker_phone": expected_worker},
            now=ref,
        )
        # Slightly decrement worker response_rate
        try:
            contact = self.kipps.get_contact_by_phone(expected_worker)
            rr = float(contact.get("custom_fields", {}).get("response_rate", 0.8))
            self.kipps.patch_contact(contact["id"], {"custom_fields": {"response_rate": round(max(0.1, rr - 0.05), 2)}})
        except KippsApiError:
            pass

        self.store.update_job_cas(job_code, job["version"], {"status": "DISPATCHING", "current_worker_phone": ""})
        return self.dispatch_next(job_code, now=ref)

    # ------------------------------------------------------------------
    # WF-03 + WF-04: Worker Response & Booking (F6, F7, T1, T3, T5)
    # ------------------------------------------------------------------
    def handle_worker_response(
        self,
        params: dict[str, Any],
        now: datetime | None = None,
    ) -> dict[str, Any]:
        ref = now_ist(now)
        ver = verify_link(params, str(self._cfg("LINK_SIGNING_SECRET")), now_ts=int(ref.timestamp()))
        if not ver["ok"]:
            return {"ok": False, "code": 403, "message": f"Invalid or expired link ({ver['reason']})"}

        job_code = str(params["j"])
        worker_phone = str(params["w"])
        action = str(params["a"]).lower()

        job = self.store.get_job(job_code)
        if not job:
            return {"ok": False, "code": 404, "message": "Job not found."}

        if job["status"] != "OFFERED" or job["current_worker_phone"] != worker_phone:
            return {"ok": False, "code": 409, "message": "This job was already taken or expired."}

        if action == "decline":
            self.store.log_event(
                job_code,
                "worker",
                "offer_declined",
                {"worker_phone": worker_phone, "busy": params.get("busy") == "1"},
                now=ref,
            )
            if params.get("busy") == "1":
                try:
                    c = self.kipps.get_contact_by_phone(worker_phone)
                    self.kipps.patch_contact(c["id"], {"custom_fields": {"available": False}})
                except KippsApiError:
                    pass
            updated = self.store.update_job_cas(
                job_code,
                job["version"],
                {"status": "DISPATCHING", "current_worker_phone": ""},
            )
            if not updated:
                return {"ok": False, "code": 409, "message": "Job state changed concurrently."}
            next_res = self.dispatch_next(job_code, now=ref)
            return {"ok": True, "code": 200, "action": "declined", "next": next_res}

        if action == "accept":
            otp = make_otp()
            updated = self.store.update_job_cas(
                job_code,
                job["version"],
                {
                    "status": "BOOKED",
                    "booked_worker_phone": worker_phone,
                    "booked_at": ref.isoformat(),
                    "otp": otp,
                },
            )
            if not updated:
                return {"ok": False, "code": 409, "message": "This job was already taken."}

            # Update worker in Kipps Contacts (busy + current_job_code)
            worker_name = worker_phone
            worker_rating = 4.5
            try:
                contact = self.kipps.get_contact_by_phone(worker_phone)
                worker_name = " ".join(
                    p for p in [contact.get("first_name", ""), contact.get("last_name", "")] if p
                ) or worker_phone
                worker_rating = contact.get("custom_fields", {}).get("rating", 4.5)
                self.kipps.patch_contact(
                    contact["id"],
                    {"custom_fields": {"available": False, "current_job_code": job_code}},
                )
            except KippsApiError:
                pass

            # Send confirmation templates to customer and worker (WF-04)
            start_url = sign_link(
                str(self._cfg("N8N_BASE_URL")),
                "/webhook/start-job",
                {"j": job_code, "w": worker_phone},
                secret=str(self._cfg("LINK_SIGNING_SECRET")),
                ttl_minutes=24 * 60,
                now_ts=int(ref.timestamp()),
            )

            self._safe_send_campaign(
                "CAMPAIGN_BOOKING_CUSTOMER_UUID",
                job["customer_phone"],
                {
                    "msg_p1": f"{worker_name} ({worker_rating}/5) — {job.get('when_text') or job.get('when_iso')}, {job.get('area_display', job.get('area'))}",
                    "msg_p2": otp,
                },
                job_code=job_code,
                now=ref,
            )
            self._safe_send_campaign(
                "CAMPAIGN_BOOKING_WORKER_UUID",
                worker_phone,
                {
                    "msg_p1": build_summary(job),
                    "msg_p2": f"{job.get('customer_name') or 'Customer'} ({job['customer_phone']})",
                    "msg_p3": start_url,
                },
                job_code=job_code,
                now=ref,
            )

            self.store.log_event(
                job_code,
                "worker",
                "job_booked",
                {"worker_phone": worker_phone, "worker_name": worker_name},
                now=ref,
            )
            return {
                "ok": True,
                "code": 200,
                "action": "booked",
                "job_code": job_code,
                "otp": otp,
                "start_url": start_url,
            }

        return {"ok": False, "code": 400, "message": "Unknown action"}

    # ------------------------------------------------------------------
    # WF-06: Start job with 4-digit OTP (F7, T10)
    # ------------------------------------------------------------------
    def handle_start_job(self, job_code: str, provided_otp: str, now: datetime | None = None) -> dict[str, Any]:
        ref = now_ist(now)
        job = self.store.get_job(job_code)
        if not job or job["status"] != "BOOKED":
            return {"ok": False, "error": "Job is not in BOOKED state"}

        res = verify_otp(
            job["otp"],
            provided_otp,
            current_tries=int(job.get("otp_tries", 0)),
            max_tries=int(self._cfg("OTP_MAX_TRIES", 3)),
        )
        if res["ok"]:
            self.store.update_job_cas(
                job_code,
                job["version"],
                {"status": "IN_PROGRESS", "started_at": ref.isoformat()},
            )
            self.store.log_event(job_code, "worker", "job_started", {}, now=ref)
            return {"ok": True, "status": "IN_PROGRESS"}

        self.store.update_job_cas(job_code, job["version"], {"otp_tries": res["tries"]})
        self.store.log_event(job_code, "worker", "otp_failed", {"tries": res["tries"]}, now=ref)
        if res["escalate"]:
            self.escalate(job_code, reason="Wrong OTP 3 times — mismatch alert", severity="HIGH", now=ref)
            return {"ok": False, "escalated": True, "tries": res["tries"]}
        return {"ok": False, "escalated": False, "tries": res["tries"]}

    # ------------------------------------------------------------------
    # WF-08: Complete & Rate (F8)
    # ------------------------------------------------------------------
    def handle_rating(self, job_code: str, stars: int, now: datetime | None = None) -> dict[str, Any]:
        ref = now_ist(now)
        if not (1 <= int(stars) <= 5):
            return {"ok": False, "error": "Rating must be 1 to 5"}
        job = self.store.get_job(job_code)
        if not job or job["status"] not in ("IN_PROGRESS", "COMPLETED"):
            return {"ok": False, "error": "Job not ready for rating"}

        worker_phone = job["booked_worker_phone"]
        self.store.update_job_cas(
            job_code,
            job["version"],
            {
                "status": "RATED",
                "completed_at": job.get("completed_at") or ref.isoformat(),
                "rating": int(stars),
            },
        )
        try:
            c = self.kipps.get_contact_by_phone(worker_phone)
            cf = c.get("custom_fields", {})
            old_rating = float(cf.get("rating", 4.0))
            old_count = int(cf.get("rating_count", 0))
            jobs_done = int(cf.get("jobs_done", 0))
            new_count = old_count + 1
            new_rating = round(((old_rating * old_count) + int(stars)) / new_count, 2)
            self.kipps.patch_contact(
                c["id"],
                {
                    "custom_fields": {
                        "rating": new_rating,
                        "rating_count": new_count,
                        "jobs_done": jobs_done + 1,
                        "current_job_code": "",
                        "available": True,
                    }
                },
            )
            self.store.log_event(
                job_code,
                "customer",
                "job_rated",
                {"stars": int(stars), "worker_phone": worker_phone, "new_rating": new_rating},
                now=ref,
            )
            return {"ok": True, "status": "RATED", "new_rating": new_rating}
        except KippsApiError as exc:
            return {"ok": False, "error": str(exc)}

    # ------------------------------------------------------------------
    # WF-09: Queue Release at 09:00 IST (T6)
    # ------------------------------------------------------------------
    def release_queued_jobs(self, now: datetime | None = None) -> list[dict[str, Any]]:
        ref = now_ist(now)
        if not is_in_send_window(
            ref,
            start=str(self._cfg("SEND_WINDOW_START", "09:00")),
            end=str(self._cfg("SEND_WINDOW_END", "20:00")),
            force=bool(self._cfg("FORCE_DISPATCH_HOURS", False)),
        ):
            return []

        queued = [j for j in self.store.list_jobs() if j["status"] == "QUEUED"]
        queued.sort(key=lambda j: j["created_at"])
        results = []
        for job in queued:
            self.store.update_job_cas(job["job_code"], job["version"], {"status": "DISPATCHING"})
            results.append(self.dispatch_next(job["job_code"], now=ref))
        return results
