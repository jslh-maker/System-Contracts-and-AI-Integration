from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv

load_dotenv()

DEFAULT_CRM_API_URL = "http://localhost:8000/api/v1/leads"
DEFAULT_EVIDENCE_LOG_PATH = "logs/evidence.jsonl"


def compute_payload_hash(payload: Any) -> str:
    """Compute a deterministic SHA-256 hex digest of a JSON-serializable payload."""
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def post_lead_to_crm(
    crm_payload: dict[str, Any],
    api_url: str | None = None,
    api_key: str | None = None,
    timeout_seconds: float = 15.0,
    max_retries: int = 2,
    backoff_seconds: float = 0.5,
) -> tuple[bool, int | None, str | None, str | None]:
    """POST validated CRM payload with Bearer auth and Idempotency-Key header."""
    resolved_url = (api_url or os.getenv("CRM_API_URL") or DEFAULT_CRM_API_URL).strip()
    if not resolved_url:
        return False, None, None, "Missing CRM_API_URL in environment."

    resolved_key = (api_key or os.getenv("CRM_API_KEY") or "").strip()
    inquiry_id = str(crm_payload.get("inquiry_id", ""))

    headers: dict[str, str] = {
        "Content-Type": "application/json",
    }
    if inquiry_id:
        headers["Idempotency-Key"] = inquiry_id
    if resolved_key:
        headers["Authorization"] = f"Bearer {resolved_key}"

    last_error: str | None = None
    last_status: int | None = None

    for attempt in range(max_retries + 1):
        try:
            response = requests.post(
                resolved_url,
                headers=headers,
                json=crm_payload,
                timeout=timeout_seconds,
            )
            last_status = response.status_code

            if 200 <= response.status_code < 300:
                record_id: str | None = None
                try:
                    resp_json = response.json()
                    if isinstance(resp_json, dict):
                        record_id = (
                            resp_json.get("id")
                            or resp_json.get("record_id")
                            or resp_json.get("lead_id")
                        )
                        if record_id is not None:
                            record_id = str(record_id)
                except ValueError:
                    record_id = None

                return True, response.status_code, record_id, None

            last_error = f"CRM API returned HTTP {response.status_code}: {response.text[:300]}"
            # Retry only on 5xx or 429 rate limits
            should_retry = response.status_code == 429 or response.status_code >= 500
        except requests.RequestException as exc:
            last_error = f"CRM API request error: {exc}"
            should_retry = True

        if attempt < max_retries and should_retry:
            time.sleep(backoff_seconds * (2**attempt))
        else:
            break

    return False, last_status, None, last_error


def append_evidence_record(
    evidence_log_path: str | Path | None,
    inquiry_id: str | None,
    trace_id: str,
    input_hash: str,
    validation_status: str,
    raw_llm_response: str | None = None,
    destination_http_status: int | None = None,
    destination_record_id: str | None = None,
    error_message: str | None = None,
) -> Path:
    """Append a single JSONL audit entry linking inquiry_id, trace_id, and outcomes."""
    resolved_path = Path(
        evidence_log_path or os.getenv("EVIDENCE_LOG_PATH") or DEFAULT_EVIDENCE_LOG_PATH
    )
    resolved_path.parent.mkdir(parents=True, exist_ok=True)

    entry = {
        "logged_at": datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z"),
        "inquiry_id": inquiry_id,
        "trace_id": trace_id,
        "input_hash": input_hash,
        "validation_status": validation_status,
        "raw_llm_response": raw_llm_response,
        "destination_http_status": destination_http_status,
        "destination_record_id": destination_record_id,
        "error_message": error_message,
    }

    with resolved_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    return resolved_path