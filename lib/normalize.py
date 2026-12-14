"""Normalization utilities: phone, area, trade, and safety-risk detection.

Pure Python standard library — safe to copy directly into n8n Python Code nodes.
"""

from __future__ import annotations

import difflib
import json
import re
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

SAFETY_KEYWORDS: tuple[str, ...] = (
    # English
    "injury",
    "injured",
    "bleeding",
    "fire",
    "burning",
    "smoke",
    "gas leak",
    "gas smell",
    "electric shock",
    "shock",
    "sparks",
    "sparking",
    "flooding",
    "flood",
    "theft",
    "stolen",
    "harassment",
    "harass",
    "abuse",
    "abusive",
    "unsafe",
    "threat",
    "emergency",
    "ambulance",
    "police",
    # Hindi / Hinglish / Punjabi transliterations
    "aag",
    "aag lagi",
    "jhatka",
    "bijli ka jhatka",
    "current laga",
    "chingari",
    "gas badboo",
    "chori",
    "chot",
    "khoon",
    "dhamki",
    "आग",
    "झटका",
    "करंट",
    "चोरी",
    "चोट",
)


def _load_json(filename: str) -> dict[str, Any]:
    with (DATA_DIR / filename).open("r", encoding="utf-8") as fh:
        return json.load(fh)


def normalize_phone(phone: str | None) -> str:
    """Normalize an Indian/E.164 phone number to +<country><digits>."""
    if not phone:
        return ""
    cleaned = re.sub(r"[\s\-\(\)\.]+", "", str(phone).strip())
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    digits = re.sub(r"\D", "", cleaned)
    if len(digits) == 10:
        return f"+91{digits}"
    if len(digits) == 11 and digits.startswith("0"):
        return f"+91{digits[1:]}"
    if len(digits) == 12 and digits.startswith("91"):
        return f"+{digits}"
    if cleaned.startswith("+") and len(digits) >= 10:
        return f"+{digits}"
    return cleaned


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[,.;:!?/\\\-_]+", " ", text.strip().lower())).strip()


def normalize_area(
    text: str | None,
    areas_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve free-text area to a canonical area key from areas.json.

    Returns: {"ok": bool, "area": str|None, "display_name": str|None, "confidence": float}
    """
    if not text or not str(text).strip():
        return {"ok": False, "area": None, "display_name": None, "confidence": 0.0}

    data = areas_data if areas_data is not None else _load_json("areas.json")
    areas: dict[str, Any] = data.get("areas", data)
    cleaned = _clean_text(str(text))

    # 1. Exact key match
    key_candidate = cleaned.replace(" ", "_")
    if key_candidate in areas:
        return {
            "ok": True,
            "area": key_candidate,
            "display_name": areas[key_candidate]["display_name"],
            "confidence": 1.0,
        }

    # 2. Exact alias match
    alias_to_key: dict[str, str] = {}
    for key, info in areas.items():
        alias_to_key[_clean_text(info["display_name"])] = key
        for alias in info.get("aliases", []):
            alias_to_key[_clean_text(alias)] = key

    if cleaned in alias_to_key:
        key = alias_to_key[cleaned]
        return {
            "ok": True,
            "area": key,
            "display_name": areas[key]["display_name"],
            "confidence": 1.0,
        }

    # 3. Substring match (prefer longest alias)
    for alias in sorted(alias_to_key.keys(), key=len, reverse=True):
        if len(alias) >= 4 and (alias in cleaned or cleaned in alias):
            key = alias_to_key[alias]
            return {
                "ok": True,
                "area": key,
                "display_name": areas[key]["display_name"],
                "confidence": 0.85,
            }

    # 4. Fuzzy match
    matches = difflib.get_close_matches(cleaned, list(alias_to_key.keys()), n=1, cutoff=0.72)
    if matches:
        key = alias_to_key[matches[0]]
        return {
            "ok": True,
            "area": key,
            "display_name": areas[key]["display_name"],
            "confidence": 0.75,
        }

    return {"ok": False, "area": None, "display_name": None, "confidence": 0.0}


def normalize_trade(
    trade_text: str | None = None,
    work_description: str | None = None,
    trades_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve trade name or infer trade from work_description using synonyms.

    Returns: {"ok": bool, "trade": str|None, "display_name": str|None}
    """
    data = trades_data if trades_data is not None else _load_json("trades.json")
    trades: dict[str, Any] = data.get("trades", data)

    def _match(raw: str) -> str | None:
        cleaned = _clean_text(raw)
        if not cleaned:
            return None
        if cleaned in trades:
            return cleaned
        # Exact synonym match first
        for key, info in trades.items():
            for syn in info.get("synonyms", []):
                if cleaned == _clean_text(syn):
                    return key
        # Word-boundary / substring synonym match
        tokens = set(cleaned.split())
        best_key: str | None = None
        best_score = 0
        for key, info in trades.items():
            score = 0
            for syn in info.get("synonyms", []):
                s = _clean_text(syn)
                if " " in s:
                    if s in cleaned:
                        score += 2
                elif s in tokens:
                    score += 1
            if score > best_score:
                best_score = score
                best_key = key
        return best_key

    for source in (trade_text or "", work_description or ""):
        found = _match(source)
        if found:
            return {
                "ok": True,
                "trade": found,
                "display_name": trades[found]["display_name"],
            }

    return {"ok": False, "trade": None, "display_name": None}


def detect_safety_risk(text: str | None) -> dict[str, Any]:
    """Check free text for emergency/safety escalation triggers (§7.9)."""
    if not text:
        return {"urgent": False, "matched": None}
    lowered = _clean_text(text)
    for kw in SAFETY_KEYWORDS:
        kw_clean = _clean_text(kw)
        if " " in kw_clean:
            if kw_clean in lowered:
                return {"urgent": True, "matched": kw}
        else:
            if re.search(rf"(?<!\w){re.escape(kw_clean)}(?!\w)", lowered):
                return {"urgent": True, "matched": kw}
    return {"urgent": False, "matched": None}
