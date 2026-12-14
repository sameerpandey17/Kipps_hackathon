"""HMAC-SHA256 signed link generation and verification (§7.6, §7.10).

Pure Python standard library — safe to copy directly into n8n Python Code nodes.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import Any
from urllib.parse import urlencode


def _canonical_payload(params: dict[str, Any]) -> str:
    """Build deterministic signing payload.

    For worker-response links with (j, w, a, e), uses exact PRD format:
    `job_code|worker_phone|action|expiry`.
    For other signed links (availability, start-job, rate), sorts key=value pairs excluding `sig`.
    """
    if all(k in params for k in ("j", "w", "a", "e")):
        return f"{params['j']}|{params['w']}|{params['a']}|{params['e']}"
    items = sorted((str(k), str(v)) for k, v in params.items() if k != "sig")
    return "|".join(f"{k}={v}" for k, v in items)


def compute_signature(params: dict[str, Any], secret: str) -> str:
    payload = _canonical_payload(params).encode("utf-8")
    return hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def sign_link(
    base_url: str,
    path: str,
    params: dict[str, Any],
    secret: str,
    ttl_minutes: int = 30,
    now_ts: int | None = None,
) -> str:
    """Create a signed URL with expiry epoch `e` and HMAC `sig`."""
    ts = int(now_ts if now_ts is not None else time.time())
    signed_params = {str(k): str(v) for k, v in params.items() if k != "sig"}
    if "e" not in signed_params:
        signed_params["e"] = str(ts + ttl_minutes * 60)
    signed_params["sig"] = compute_signature(signed_params, secret)
    base = base_url.rstrip("/")
    clean_path = "/" + path.lstrip("/")
    return f"{base}{clean_path}?{urlencode(signed_params)}"


def verify_link(
    params: dict[str, Any],
    secret: str,
    now_ts: int | None = None,
) -> dict[str, Any]:
    """Verify HMAC signature and expiry timestamp.

    Returns: {"ok": bool, "reason": str|None}
    """
    sig = str(params.get("sig") or "").strip()
    if not sig:
        return {"ok": False, "reason": "missing_signature"}

    exp_raw = params.get("e")
    if exp_raw is None or str(exp_raw).strip() == "":
        return {"ok": False, "reason": "missing_expiry"}

    try:
        exp_ts = int(exp_raw)
    except (TypeError, ValueError):
        return {"ok": False, "reason": "invalid_expiry"}

    ts = int(now_ts if now_ts is not None else time.time())
    if ts > exp_ts:
        return {"ok": False, "reason": "expired"}

    expected = compute_signature(params, secret)
    if not hmac.compare_digest(sig.lower(), expected.lower()):
        return {"ok": False, "reason": "invalid_signature"}

    return {"ok": True, "reason": None}
