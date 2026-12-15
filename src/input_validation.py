from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

INQUIRY_ID_PATTERN = re.compile(r"^INQ-\d{4}-\d{4,}$")
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ALLOWED_CHANNELS = ("email", "web_form", "referral")


class InquiryInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    inquiry_id: str = Field(..., min_length=1)
    received_at: str = Field(..., min_length=1)
    sender_email: str = Field(..., min_length=1)
    subject: str = Field(..., min_length=3, max_length=200)
    body_text: str = Field(..., min_length=10)
    company_name: str | None = Field(default=None, max_length=120)
    source_channel: Literal["email", "web_form", "referral"] = Field(default="email")

    @field_validator("inquiry_id")
    @classmethod
    def validate_inquiry_id(cls, value: str) -> str:
        trimmed = value.strip()
        if not INQUIRY_ID_PATTERN.match(trimmed):
            raise ValueError("inquiry_id must match pattern ^INQ-\\d{4}-\\d{4,}$")
        return trimmed

    @field_validator("received_at")
    @classmethod
    def validate_received_at(cls, value: str) -> str:
        text = value.strip()
        # Accept ISO-8601 UTC timestamps ending with 'Z' or '+00:00'
        normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
        try:
            parsed = datetime.fromisoformat(normalized)
        except ValueError as exc:
            raise ValueError("received_at must be a valid ISO-8601 UTC timestamp") from exc
        if parsed.tzinfo is None or parsed.utcoffset().total_seconds() != 0:
            raise ValueError("received_at must be in UTC (e.g., 2026-12-14T09:15:00Z)")
        return text

    @field_validator("sender_email")
    @classmethod
    def validate_sender_email(cls, value: str) -> str:
        email = value.strip()
        if not EMAIL_PATTERN.match(email):
            raise ValueError("sender_email must be a valid email address")
        return email

    @field_validator("subject")
    @classmethod
    def validate_subject(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("subject cannot be empty or whitespace-only")
        return value

    @field_validator("body_text")
    @classmethod
    def validate_body_text(cls, value: str) -> str:
        if len(value.strip()) < 10:
            raise ValueError("body_text must be at least 10 non-whitespace characters")
        return value

    @field_validator("company_name")
    @classmethod
    def validate_company_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value.strip():
            raise ValueError("company_name cannot be empty or whitespace-only when provided")
        return value


def load_seen_inquiry_ids(evidence_log_path: Path) -> set[str]:
    """Read previously processed/passed inquiry_ids from the JSONL evidence log."""
    seen: set[str] = set()
    if not evidence_log_path.exists():
        return seen

    with evidence_log_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            inquiry_id = record.get("inquiry_id")
            status = record.get("validation_status")
            if isinstance(inquiry_id, str) and status == "passed":
                seen.add(inquiry_id)
    return seen


def validate_inquiry_payload(
    raw_data: Any,
    seen_inquiry_ids: set[str] | None = None,
) -> tuple[bool, InquiryInput | None, list[str]]:
    """Validate raw input data against Input Contract and deduplication rules."""
    if not isinstance(raw_data, dict):
        return False, None, ["Input payload must be a JSON object."]

    try:
        validated = InquiryInput.model_validate(raw_data)
    except Exception as exc:
        errors = [err.get("msg", str(exc)) for err in getattr(exc, "errors", lambda: [])()]
        return False, None, errors or [str(exc)]

    if seen_inquiry_ids and validated.inquiry_id in seen_inquiry_ids:
        return False, None, [f"Duplicate inquiry_id '{validated.inquiry_id}' already processed."]

    return True, validated, []


def validate_inquiry_file(
    input_path: Path,
    evidence_log_path: Path | None = None,
) -> tuple[bool, InquiryInput | None, list[str]]:
    """Load a JSON file from disk and validate it."""
    if not input_path.exists():
        return False, None, [f"Input file not found: {input_path}"]

    try:
        raw_text = input_path.read_text(encoding="utf-8")
        raw_data = json.loads(raw_text)
    except (OSError, json.JSONDecodeError) as exc:
        return False, None, [f"Invalid JSON input: {exc}"]

    seen_ids = load_seen_inquiry_ids(evidence_log_path) if evidence_log_path else set()
    return validate_inquiry_payload(raw_data, seen_inquiry_ids=seen_ids)