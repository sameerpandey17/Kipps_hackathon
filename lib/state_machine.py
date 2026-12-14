"""Job state machine, OTP generation, summary builder, and idempotency helpers.

Pure Python standard library — safe to copy directly into n8n Python Code nodes.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Any

from lib.time_utils import now_ist

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "NEW": {"QUEUED", "DISPATCHING", "ESCALATED", "CANCELLED"},
    "QUEUED": {"DISPATCHING", "ESCALATED", "CANCELLED"},
    "DISPATCHING": {"OFFERED", "NO_WORKER", "ESCALATED", "CANCELLED"},
    "OFFERED": {"BOOKED", "DISPATCHING", "NO_WORKER", "ESCALATED", "CANCELLED"},
    "BOOKED": {"IN_PROGRESS", "ESCALATED", "CANCELLED"},
    "IN_PROGRESS": {"COMPLETED", "ESCALATED"},
    "COMPLETED": {"RATED"},
    "NO_WORKER": {"DISPATCHING", "ESCALATED"},
    "RATED": set(),
    "CANCELLED": set(),
    "ESCALATED": set(),
}


def next_status(current: str, target: str) -> dict[str, Any]:
    """Validate a job status transition against §6.2."""
    cur = str(current).strip().upper()
    tgt = str(target).strip().upper()
    if cur not in ALLOWED_TRANSITIONS:
        return {"ok": False, "status": cur, "error": f"Unknown current status: {cur}"}
    if tgt not in ALLOWED_TRANSITIONS:
        return {"ok": False, "status": cur, "error": f"Unknown target status: {tgt}"}
    if tgt not in ALLOWED_TRANSITIONS[cur]:
        return {
            "ok": False,
            "status": cur,
            "error": f"Illegal status transition: {cur} -> {tgt}",
        }
    return {"ok": True, "status": tgt, "error": None}


def make_job_code(sequence: int, now: datetime | None = None) -> str:
    """Format job code as J-YYYYMMDD-0001 in IST."""
    ref = now_ist(now)
    return f"J-{ref.strftime('%Y%m%d')}-{int(sequence):04d}"


def make_otp() -> str:
    """Generate a cryptographically random 4-digit OTP (1000-9999)."""
    return f"{secrets.randbelow(9000) + 1000}"


def verify_otp(expected: str, provided: str, current_tries: int = 0, max_tries: int = 3) -> dict[str, Any]:
    """Validate OTP and track escalation threshold (§7.7, §7.9)."""
    if current_tries >= max_tries:
        return {"ok": False, "tries": current_tries, "escalate": True, "reason": "max_tries_reached"}
    if str(provided).strip() == str(expected).strip():
        return {"ok": True, "tries": current_tries, "escalate": False, "reason": None}
    new_tries = current_tries + 1
    return {
        "ok": False,
        "tries": new_tries,
        "escalate": new_tries >= max_tries,
        "reason": "wrong_otp",
    }


def build_summary(job: dict[str, Any], max_len: int = 120) -> str:
    """Build concise ≤120-char offer summary for WhatsApp template {{1}}."""
    trade = str(job.get("trade", "Worker")).strip().title()
    area = str(job.get("area_display") or job.get("area", "")).replace("_", " ").title()
    when_label = str(job.get("when_label") or job.get("when_text") or job.get("when_iso") or "").strip()
    budget = job.get("budget_max_inr")
    budget_str = f"budget Rs {int(budget)}" if budget else "budget flexible"
    desc = str(job.get("work_description") or "").strip()

    parts = [p for p in [trade, area, when_label, budget_str] if p]
    summary = ", ".join(parts)
    if desc and len(summary) + len(desc) + 3 <= max_len:
        summary = f"{summary} ({desc})"
    if len(summary) > max_len:
        summary = summary[: max_len - 1].rstrip() + "…"
    return summary


def idempotency_fingerprint(customer_phone: str, work_description: str, when_iso: str) -> str:
    """Deterministic fingerprint for 10-minute duplicate intake detection (§7.2)."""
    raw = "|".join(
        [
            str(customer_phone).strip().lower(),
            " ".join(str(work_description).strip().lower().split()),
            str(when_iso).strip(),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def find_duplicate_job(
    existing_jobs: list[dict[str, Any]],
    customer_phone: str,
    work_description: str,
    when_iso: str,
    now: datetime | None = None,
    window_minutes: int = 10,
) -> dict[str, Any] | None:
    """Return existing job if same (phone, description, when_iso) arrived within window_minutes."""
    ref = now_ist(now)
    cutoff = ref - timedelta(minutes=window_minutes)
    target_fp = idempotency_fingerprint(customer_phone, work_description, when_iso)

    for job in existing_jobs:
        created_raw = job.get("created_at")
        if not created_raw:
            continue
        try:
            created_dt = datetime.fromisoformat(str(created_raw).replace("Z", "+00:00"))
        except ValueError:
            continue
        created_dt = now_ist(created_dt)
        if created_dt < cutoff:
            continue
        fp = idempotency_fingerprint(
            job.get("customer_phone", ""),
            job.get("work_description", ""),
            job.get("when_iso", ""),
        )
        if fp == target_fp:
            return job
    return None
