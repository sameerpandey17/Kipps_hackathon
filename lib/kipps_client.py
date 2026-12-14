"""Safe Kipps.AI HTTP client wrapper (§10.3, §16).

- Honours DRY_RUN=true (never POSTs to /campaign/webhook/*/inbound/ when DRY_RUN is enabled).
- Retries HTTP 429 with exponential backoff.
- Never prints or logs the API key.
- Pure Python stdlib (urllib) so it works anywhere without extra dependencies.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


class KippsApiError(Exception):
    def __init__(self, status_code: int, message: str, body: Any = None):
        super().__init__(f"Kipps API error {status_code}: {message}")
        self.status_code = status_code
        self.body = body


class KippsClient:
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        dry_run: bool | None = None,
        max_retries: int = 2,
        backoff_seconds: float = 0.5,
        timeout: float = 15.0,
    ):
        self.base_url = (base_url or os.getenv("KIPPS_BASE_URL", "http://127.0.0.1:8001")).rstrip("/")
        self.api_key = api_key if api_key is not None else os.getenv("KIPPS_API_KEY", "")
        if dry_run is None:
            self.dry_run = os.getenv("DRY_RUN", "true").strip().lower() in ("true", "1", "yes")
        else:
            self.dry_run = dry_run
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self.timeout = timeout
        self.dry_run_log: list[dict[str, Any]] = []

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | list[Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> Any:
        url = f"{self.base_url}/{path.lstrip('/')}"
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        if self.api_key:
            headers["Authorization"] = f"Api-Key {self.api_key}"
        if extra_headers:
            headers.update(extra_headers)

        data = json.dumps(body).encode("utf-8") if body is not None else None

        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(url=url, data=data, headers=headers, method=method.upper())
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    raw = resp.read().decode("utf-8")
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as exc:
                raw_err = exc.read().decode("utf-8", errors="replace")
                try:
                    parsed_err = json.loads(raw_err)
                except ValueError:
                    parsed_err = raw_err
                if exc.code == 429 and attempt < self.max_retries:
                    time.sleep(self.backoff_seconds * (2**attempt))
                    continue
                raise KippsApiError(exc.code, str(exc.reason), parsed_err) from exc
            except urllib.error.URLError as exc:
                if attempt < self.max_retries:
                    time.sleep(self.backoff_seconds * (2**attempt))
                    continue
                raise KippsApiError(0, str(exc.reason)) from exc

    # --- Health & Account ---
    def get_organizations(self) -> Any:
        return self._request("GET", "/tenant/organizations/")

    def get_whatsapp_users(self) -> Any:
        return self._request("GET", "/integrations/whatsapp-user/")

    # --- Schema setup ---
    def create_tag(self, name: str) -> Any:
        return self._request("POST", "/api/v1/contacts/tags/", {"name": name})

    def create_custom_field(
        self,
        name: str,
        field_type: str,
        options: list[str] | None = None,
    ) -> Any:
        payload: dict[str, Any] = {"name": name, "type": field_type}
        if options:
            payload["options"] = options
        return self._request("POST", "/api/v1/contacts/custom-fields/", payload)

    # --- Contacts ---
    def bulk_upload_csv(self, csv_text: str) -> Any:
        return self._request("POST", "/api/v1/contacts/contacts/bulk_upload_text/", {"csv_text": csv_text})

    def upsert_contact(
        self,
        phone_number: str,
        first_name: str = "",
        last_name: str = "",
        tags: list[str] | None = None,
        custom_fields: dict[str, Any] | None = None,
        source: str = "WHATSAPP",
    ) -> Any:
        payload: dict[str, Any] = {
            "phone_number": phone_number,
            "source": source,
        }
        if first_name:
            payload["first_name"] = first_name
        if last_name:
            payload["last_name"] = last_name
        if tags is not None:
            payload["tags"] = tags
        if custom_fields is not None:
            payload["custom_fields"] = custom_fields
        return self._request("POST", "/api/v1/contacts/contacts/", payload)

    def patch_contact(self, contact_id: str | int, updates: dict[str, Any]) -> Any:
        return self._request("PATCH", f"/api/v1/contacts/contacts/{contact_id}/", updates)

    def filter_contacts(
        self,
        tags: list[str] | None = None,
        tag_logic: str = "AND",
        filters: list[dict[str, Any]] | None = None,
        filter_logic: str = "AND",
        page_size: int = 1000,
    ) -> list[dict[str, Any]]:
        """Paginate through /api/v1/contacts/contacts/filter/ until exhausted."""
        all_results: list[dict[str, Any]] = []
        page = 1
        while True:
            body: dict[str, Any] = {
                "filters": filters or [],
                "filter_logic": filter_logic,
                "tags": tags or [],
                "tag_logic": tag_logic,
            }
            resp = self._request("POST", f"/api/v1/contacts/contacts/filter/?page={page}&page_size={page_size}", body)
            if isinstance(resp, list):
                all_results.extend(resp)
                break
            results = resp.get("results", [])
            all_results.extend(results)
            if not resp.get("next") or len(results) < page_size:
                break
            page += 1
        return all_results

    def get_contact_by_phone(self, phone_number: str) -> Any:
        encoded = urllib.parse.quote(phone_number, safe="")
        return self._request("GET", f"/api/v1/contacts/view-details/{encoded}/")

    # --- Campaigns & Outbound ---
    def get_campaign(self, campaign_uuid: str) -> Any:
        return self._request("GET", f"/campaign/campaigns/{campaign_uuid}/")

    def start_campaign(self, campaign_uuid: str) -> Any:
        return self._request("POST", f"/campaign/campaigns/{campaign_uuid}/start/", {})

    def resume_campaign(self, campaign_uuid: str) -> Any:
        return self._request("POST", f"/campaign/campaigns/{campaign_uuid}/resume/", {})

    def get_whatsapp_status(self, campaign_uuid: str) -> Any:
        return self._request("GET", f"/campaign/whatsapp-status/{campaign_uuid}/")

    def trigger_inbound_campaign(
        self,
        campaign_uuid: str,
        phone_number: str,
        fields: dict[str, Any],
        trigger_token: str | None = None,
    ) -> dict[str, Any]:
        """POST to /campaign/webhook/{campaign_uuid}/inbound/.

        Sends both `phone` and `phone_number` (§4.3).
        In DRY_RUN mode, records the intended payload and never sends.
        """
        payload = {
            "phone": phone_number,
            "phone_number": phone_number,
            **fields,
        }
        if self.dry_run:
            entry = {
                "dry_run": True,
                "campaign_uuid": campaign_uuid,
                "payload": payload,
            }
            self.dry_run_log.append(entry)
            return entry

        extra_headers = {"X-Trigger-Token": trigger_token} if trigger_token else None
        return self._request("POST", f"/campaign/webhook/{campaign_uuid}/inbound/", payload, extra_headers)
