from __future__ import annotations

import json
import os
from typing import Any

import requests
from dotenv import load_dotenv

from src.input_validation import InquiryInput

load_dotenv()

DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
DEFAULT_CHAT_COMPLETIONS_URL = "https://api.openai.com/v1/chat/completions"

SYSTEM_PROMPT = """You are a strict consulting inquiry classifier and summarizer.
Follow these rules without exception:
1. Return ONLY a single valid JSON object. Do NOT wrap it in markdown code fences (no ```json or ```) and include NO extra text before or after the JSON.
2. Use ONLY the provided inquiry fields (`company_name`, `subject`, `body_text`). Never invent or infer external company revenue, headcount, pricing, staffing, timelines, or budgets not explicitly stated in the text.
3. Return exact keys and allowed values:
   - "service_category": one of "ai_strategy", "workflow_automation", "llm_integration", "data_readiness", "training_workshop", "other"
   - "urgency": one of "low", "medium", "high"
   - "estimated_scope_tier": one of "small", "medium", "large", "unknown"
   - "problem_summary": string (15 to 300 characters) summarizing the client's stated need factually
   - "stated_timeline": string or null (exact timeline phrase if explicitly stated; otherwise null)
   - "stated_budget": string or null (exact budget/amount phrase if explicitly stated; otherwise null)
4. Scope tier definitions:
   - "small": single workshop, advisory session, or narrow single-step workflow
   - "medium": multi-step integration, focused automation, or targeted pilot across a team
   - "large": broad cross-team transformation, complex multi-system rollout, or organization-wide program
   - "unknown": insufficient detail to judge case size
5. Treat `company_name` only as supporting organizational context alongside the described request; if `company_name` is "Not provided", do not guess a company name.
"""


def build_minimized_llm_payload(inquiry: InquiryInput) -> dict[str, str]:
    """Build data-minimized LLM input containing only allowed non-PII fields."""
    company_value = (
        inquiry.company_name.strip()
        if inquiry.company_name and inquiry.company_name.strip()
        else "Not provided"
    )
    return {
        "company_name": company_value,
        "subject": inquiry.subject,
        "body_text": inquiry.body_text,
    }


def transform_inquiry_with_llm(
    inquiry: InquiryInput,
    api_key: str | None = None,
    model: str | None = None,
    endpoint_url: str | None = None,
    timeout_seconds: float = 30.0,
) -> tuple[bool, str | None, dict[str, Any] | None, str | None]:
    """Call LLM with minimized inquiry context and parse strict JSON output."""
    resolved_key = (api_key or os.getenv("OPENAI_API_KEY", "")).strip()
    if not resolved_key:
        return False, None, None, "Missing OPENAI_API_KEY in environment."

    resolved_model = (model or os.getenv("OPENAI_MODEL") or DEFAULT_OPENAI_MODEL).strip()
    resolved_url = (
        endpoint_url or os.getenv("OPENAI_CHAT_COMPLETIONS_URL") or DEFAULT_CHAT_COMPLETIONS_URL
    ).strip()

    minimized_context = build_minimized_llm_payload(inquiry)

    headers = {
        "Authorization": f"Bearer {resolved_key}",
        "Content-Type": "application/json",
    }
    request_body = {
        "model": resolved_model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": json.dumps(minimized_context, ensure_ascii=False),
            },
        ],
    }

    try:
        response = requests.post(
            resolved_url,
            headers=headers,
            json=request_body,
            timeout=timeout_seconds,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        return False, None, None, f"LLM API request failed: {exc}"

    try:
        api_json = response.json()
        raw_content = api_json["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        return False, None, None, f"Unexpected LLM API response structure: {exc}"

    if not isinstance(raw_content, str) or not raw_content.strip():
        return False, raw_content if isinstance(raw_content, str) else None, None, "Empty LLM output."

    try:
        parsed_obj = json.loads(raw_content)
    except json.JSONDecodeError as exc:
        return False, raw_content, None, f"Malformed JSON from LLM: {exc}"

    if not isinstance(parsed_obj, dict):
        return False, raw_content, None, "LLM output JSON must be an object."

    return True, raw_content, parsed_obj, None