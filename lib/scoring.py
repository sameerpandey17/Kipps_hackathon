"""Worker matching and deterministic ranking (§7.4).

Pure Python standard library — safe to copy directly into n8n Python Code nodes.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

DEFAULT_WEIGHTS: dict[str, float] = {
    "area": 0.40,
    "rating": 0.25,
    "response_rate": 0.15,
    "budget_fit": 0.10,
    "fairness": 0.10,
}


def _load_areas() -> dict[str, Any]:
    with (DATA_DIR / "areas.json").open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _to_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    return str(val).strip().lower() in ("true", "1", "yes", "on")


def _to_float(val: Any, default: float = 0.0) -> float:
    if val is None or val == "":
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _get_field(worker: dict[str, Any], key: str, default: Any = None) -> Any:
    cf = worker.get("custom_fields")
    if isinstance(cf, dict) and key in cf:
        return cf[key]
    return worker.get(key, default)


def _parse_csv_list(val: Any) -> list[str]:
    if not val:
        return []
    if isinstance(val, list):
        return [str(x).strip().lower() for x in val if str(x).strip()]
    return [x.strip().lower() for x in str(val).split(",") if x.strip()]


def score_workers(
    workers: list[dict[str, Any]],
    job: dict[str, Any],
    areas_data: dict[str, Any] | None = None,
    weights: dict[str, float] | None = None,
    recent_job_counts: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Filter and rank eligible workers deterministically.

    Returns:
        {
            "candidates": [...],        # ranked list with score, breakdown, why
            "lowest_min_charge": int|None,
            "excluded_for_budget": int,
        }
    """
    w = {**DEFAULT_WEIGHTS, **(weights or {})}
    adata = areas_data if areas_data is not None else _load_areas()
    areas_map: dict[str, Any] = adata.get("areas", adata)
    counts = recent_job_counts or {}

    job_trade = str(job.get("trade", "")).strip().lower()
    job_area = str(job.get("area", "")).strip().lower()
    job_urgency = str(job.get("urgency", "scheduled")).strip().lower()
    budget_max = job.get("budget_max_inr")
    budget_flexible = _to_bool(job.get("budget_flexible", False))
    tried = set(job.get("tried_phones", []) or [])

    adjacent_areas = set(areas_map.get(job_area, {}).get("adjacent", []))

    eligible_base: list[dict[str, Any]] = []
    min_charges: list[int] = []

    for worker in workers:
        phone = str(worker.get("phone_number") or worker.get("phone") or "").strip()
        if not phone or phone in tried:
            continue

        trade = str(_get_field(worker, "trade", "")).strip().lower()
        if job_trade and trade != job_trade:
            continue

        if not _to_bool(_get_field(worker, "available", False)):
            continue

        current_job = str(_get_field(worker, "current_job_code", "") or "").strip()
        if current_job:
            continue

        min_charge = int(_to_float(_get_field(worker, "min_charge_inr", 0), 0))
        if min_charge > 0:
            min_charges.append(min_charge)
        eligible_base.append(worker)

    scored: list[dict[str, Any]] = []
    zero_area_backup: list[dict[str, Any]] = []
    excluded_for_budget = 0

    for worker in eligible_base:
        phone = str(worker.get("phone_number") or worker.get("phone") or "").strip()
        name = " ".join(
            p for p in [str(worker.get("first_name") or "").strip(), str(worker.get("last_name") or "").strip()] if p
        ) or phone

        min_charge = int(_to_float(_get_field(worker, "min_charge_inr", 0), 0))
        if budget_max is not None and not budget_flexible:
            if min_charge > _to_float(budget_max, 0):
                excluded_for_budget += 1
                continue
            budget_fit = 1.0
        else:
            budget_fit = 1.0 if (budget_max is None or min_charge <= _to_float(budget_max, 0)) else 0.5

        primary_area = str(_get_field(worker, "primary_area", "")).strip().lower()
        service_areas = set(_parse_csv_list(_get_field(worker, "service_areas", "")))

        if primary_area == job_area:
            area_score = 1.0
            area_reason = "primary area"
        elif job_area in service_areas:
            area_score = 0.7
            area_reason = "service area"
        elif primary_area in adjacent_areas or bool(service_areas & adjacent_areas):
            area_score = 0.4
            area_reason = "adjacent area"
        else:
            area_score = 0.0
            area_reason = "outside area"

        rating = max(0.0, min(5.0, _to_float(_get_field(worker, "rating", 4.0), 4.0)))
        rating_norm = rating / 5.0
        response_rate = max(0.0, min(1.0, _to_float(_get_field(worker, "response_rate", 0.8), 0.8)))

        jobs_24h = max(0, int(counts.get(phone, 0)))
        fairness = round(1.0 / (1.0 + jobs_24h), 4)

        total = (
            w["area"] * area_score
            + w["rating"] * rating_norm
            + w["response_rate"] * response_rate
            + w["budget_fit"] * budget_fit
            + w["fairness"] * fairness
        )
        total = round(total, 4)

        entry = {
            "phone_number": phone,
            "name": name,
            "contact_id": worker.get("id"),
            "rating": rating,
            "min_charge_inr": min_charge,
            "response_rate": response_rate,
            "languages": _parse_csv_list(_get_field(worker, "languages", "en")),
            "score": total,
            "breakdown": {
                "area": area_score,
                "rating_norm": round(rating_norm, 4),
                "response_rate": response_rate,
                "budget_fit": budget_fit,
                "fairness": fairness,
            },
            "why": (
                f"{name}: score={total:.3f} ({area_reason}, rating={rating:.1f}/5, "
                f"resp={int(response_rate * 100)}%, min=Rs{min_charge})"
            ),
        }

        if area_score == 0.0:
            zero_area_backup.append(entry)
        else:
            scored.append(entry)

    # Drop area=0 unless urgency=="now" and no other candidates
    final_list = scored if scored else (zero_area_backup if job_urgency == "now" else [])

    # Deterministic sort: highest score, then highest response_rate, then phone_number asc
    final_list.sort(key=lambda c: (-c["score"], -c["response_rate"], c["phone_number"]))

    return {
        "candidates": final_list,
        "lowest_min_charge": min(min_charges) if min_charges else None,
        "excluded_for_budget": excluded_for_budget,
    }
