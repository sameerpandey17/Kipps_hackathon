"""IST time parsing and send-window utilities.

Pure Python standard library — safe to copy directly into n8n Python Code nodes.
"""

from __future__ import annotations

import re
from datetime import datetime, time, timedelta, timezone
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30))

TIME_OF_DAY_DEFAULTS: dict[str, tuple[int, int]] = {
    "subah": (10, 0),
    "morning": (10, 0),
    "savere": (9, 30),
    "dopahar": (14, 0),
    "afternoon": (14, 0),
    "shaam": (17, 30),
    "sham": (17, 30),
    "evening": (17, 30),
    "raat": (20, 0),
    "night": (20, 0),
}


def now_ist(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(IST)
    if now.tzinfo is None:
        return now.replace(tzinfo=IST)
    return now.astimezone(IST)


def _extract_clock_time(text: str) -> tuple[int, int] | None:
    """Parse clock times like '10am', '10:30 am', '14:00', '10 baje', '5:30 pm'."""
    t = text.lower()
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", t)
    if m:
        hour = int(m.group(1))
        minute = int(m.group(2) or 0)
        ampm = m.group(3)
        if hour < 1 or hour > 12 or minute > 59:
            return None
        if ampm == "pm" and hour != 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
        return (hour, minute)

    m_baje = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*baje\b", t)
    if m_baje:
        hour = int(m_baje.group(1))
        minute = int(m_baje.group(2) or 0)
        if hour > 23 or minute > 59:
            return None
        if any(w in t for w in ("shaam", "sham", "evening", "dopahar", "afternoon", "raat", "night")) and 1 <= hour <= 11:
            hour += 12
        return (hour, minute)

    m_24 = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", t)
    if m_24:
        return (int(m_24.group(1)), int(m_24.group(2)))

    return None


def parse_when(
    when_iso: str | None = None,
    when_text: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Parse ISO or natural-language time in IST and reject past times.

    Returns: {"ok": bool, "when_iso": str|None, "urgency": str|None, "error": str|None}
    """
    ref = now_ist(now)
    grace_cutoff = ref - timedelta(minutes=5)

    # 1. Try explicit ISO-8601 first
    if when_iso and str(when_iso).strip():
        raw = str(when_iso).strip().replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            return {
                "ok": False,
                "when_iso": None,
                "urgency": None,
                "error": f"Invalid ISO timestamp: {when_iso}",
            }
        dt = dt.replace(tzinfo=IST) if dt.tzinfo is None else dt.astimezone(IST)
        if dt < grace_cutoff:
            return {
                "ok": False,
                "when_iso": None,
                "urgency": None,
                "error": "Requested time is in the past",
            }
        urgency = _infer_urgency(dt, ref)
        return {"ok": True, "when_iso": dt.isoformat(), "urgency": urgency, "error": None}

    # 2. Natural-language fallback (English / Hinglish / Punjabi)
    text = (when_text or "").strip().lower()
    if not text:
        return {
            "ok": False,
            "when_iso": None,
            "urgency": None,
            "error": "Preferred time is missing",
        }

    if any(w in text for w in ("abhi", "now", "asap", "urgent", "turant", "immediately", "right now")):
        dt = (ref + timedelta(minutes=15)).replace(second=0, microsecond=0)
        return {"ok": True, "when_iso": dt.isoformat(), "urgency": "now", "error": None}

    day_offset = 0
    if any(w in text for w in ("parso", "day after tomorrow")):
        day_offset = 2
    elif any(w in text for w in ("kal", "tomorrow", "tmrw")):
        day_offset = 1
    elif any(w in text for w in ("aaj", "today")):
        day_offset = 0

    clock = _extract_clock_time(text)
    if clock is None:
        for kw, default_hm in TIME_OF_DAY_DEFAULTS.items():
            if kw in text:
                clock = default_hm
                break

    if clock is None:
        return {
            "ok": False,
            "when_iso": None,
            "urgency": None,
            "error": f"Could not understand preferred time: '{when_text}'",
        }

    target_date = (ref + timedelta(days=day_offset)).date()
    dt = datetime(target_date.year, target_date.month, target_date.day, clock[0], clock[1], tzinfo=IST)

    if dt < grace_cutoff:
        return {
            "ok": False,
            "when_iso": None,
            "urgency": None,
            "error": "Requested time is in the past",
        }

    return {
        "ok": True,
        "when_iso": dt.isoformat(),
        "urgency": _infer_urgency(dt, ref),
        "error": None,
    }


def _infer_urgency(target: datetime, ref: datetime) -> str:
    delta = target - ref
    if delta <= timedelta(hours=2):
        return "now"
    if target.date() == ref.date():
        return "today"
    return "scheduled"


def _parse_hhmm(hhmm: str) -> time:
    parts = hhmm.strip().split(":")
    return time(int(parts[0]), int(parts[1]))


def is_in_send_window(
    now: datetime | None = None,
    start: str = "09:00",
    end: str = "20:00",
    force: bool = False,
) -> bool:
    """Return True if current IST time is within [start, end) or force=True."""
    if force:
        return True
    ref = now_ist(now)
    t = ref.time().replace(tzinfo=None)
    return _parse_hhmm(start) <= t < _parse_hhmm(end)
