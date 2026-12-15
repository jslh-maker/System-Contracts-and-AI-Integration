from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.input_validation import InquiryInput

ServiceCategory = Literal[
    "ai_strategy",
    "workflow_automation",
    "llm_integration",
    "data_readiness",
    "training_workshop",
    "other",
]
UrgencyLevel = Literal["low", "medium", "high"]
ScopeTier = Literal["small", "medium", "large", "unknown"]

SCOPE_TIER_VALUE_BANDS: dict[ScopeTier, str] = {
    "small": "EUR 5k-15k (indicative)",
    "medium": "EUR 15k-50k (indicative)",
    "large": "EUR 50k-150k+ (indicative)",
    "unknown": "TBD - Discovery",
}

SCOPE_TIER_RESOURCES: dict[ScopeTier, str] = {
    "small": "1 Advisory Consultant (1-2 weeks)",
    "medium": "1 Lead Consultant + 1 AI Engineer (4-8 weeks)",
    "large": "1 Engagement Manager + 2 Engineers + 1 Data/AI Specialist (8-16 weeks)",
    "unknown": "1 Principal Consultant for scoping discovery (1 week)",
}


class LLMClassificationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service_category: ServiceCategory
    urgency: UrgencyLevel
    estimated_scope_tier: ScopeTier
    problem_summary: str = Field(..., min_length=15, max_length=300)
    stated_timeline: str | None = None
    stated_budget: str | None = None

    @field_validator("problem_summary")
    @classmethod
    def validate_problem_summary(cls, value: str) -> str:
        trimmed = value.strip()
        if len(trimmed) < 15:
            raise ValueError("problem_summary must be at least 15 non-whitespace characters")
        if len(trimmed) > 300:
            raise ValueError("problem_summary must be at most 300 characters")
        return trimmed

    @field_validator("stated_timeline", "stated_budget")
    @classmethod
    def normalize_optional_phrase(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        return trimmed if trimmed else None


def validate_llm_output(
    raw_llm_output: Any,
) -> tuple[bool, LLMClassificationOutput | None, list[str]]:
    """Validate raw LLM output against the strict LLM Contract schema and allowed enums."""
    if not isinstance(raw_llm_output, dict):
        return False, None, ["LLM output must be a JSON object."]

    try:
        validated = LLMClassificationOutput.model_validate(raw_llm_output)
    except Exception as exc:
        errors = [
            f"{'.'.join(str(part) for part in err.get('loc', []))}: {err.get('msg', 'invalid')}"
            if err.get("loc")
            else err.get("msg", str(exc))
            for err in getattr(exc, "errors", lambda: [])()
        ]
        return False, None, errors or [str(exc)]

    return True, validated, []


def build_crm_payload(
    inquiry: InquiryInput,
    llm_output: LLMClassificationOutput,
    trace_id: str | None = None,
    processed_at: str | None = None,
) -> dict[str, Any]:
    """Combine deterministic input/enrichment fields with validated LLM fields."""
    resolved_trace_id = trace_id or str(uuid.uuid4())
    resolved_processed_at = (
        processed_at
        or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    )
    resolved_company = (
        inquiry.company_name.strip()
        if inquiry.company_name and inquiry.company_name.strip()
        else "Unknown"
    )
    scope_tier = llm_output.estimated_scope_tier

    return {
        "inquiry_id": inquiry.inquiry_id,
        "trace_id": resolved_trace_id,
        "received_at": inquiry.received_at,
        "processed_at": resolved_processed_at,
        "sender_email": inquiry.sender_email,
        "company_name": resolved_company,
        "source_channel": inquiry.source_channel,
        "service_category": llm_output.service_category,
        "urgency": llm_output.urgency,
        "estimated_scope_tier": scope_tier,
        "indicative_value_band": SCOPE_TIER_VALUE_BANDS[scope_tier],
        "suggested_resources": SCOPE_TIER_RESOURCES[scope_tier],
        "problem_summary": llm_output.problem_summary,
        "stated_timeline": llm_output.stated_timeline,
        "stated_budget": llm_output.stated_budget,
    }