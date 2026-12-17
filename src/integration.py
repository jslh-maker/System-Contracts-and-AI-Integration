from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from src.crm_client import (
    DEFAULT_EVIDENCE_LOG_PATH,
    append_evidence_record,
    compute_payload_hash,
    post_lead_to_crm,
)
from src.input_validation import load_seen_inquiry_ids, validate_inquiry_payload
from src.llm_transform import transform_inquiry_with_llm
from src.output_validation import build_crm_payload, validate_llm_output

load_dotenv()

def _find_ungrounded_fields(
    stated_timeline: str | None,
    stated_budget: str | None,
    subject: str,
    body_text: str,
) -> list[str]:
    """Ensure non-null stated_timeline and stated_budget appear in the inquiry text."""
    source_text = f"{subject}\n{body_text}".lower()
    ungrounded: list[str] = []

    for field_name, value in (
        ("stated_timeline", stated_timeline),
        ("stated_budget", stated_budget),
    ):
        if value and value.strip().lower() not in source_text:
            ungrounded.append(
                f"{field_name} ('{value}') is not grounded in inquiry text."
            )

    return ungrounded

def run_pipeline(
    input_path: Path,
    evidence_log_path: Path | None = None,
    dry_run: bool = False,
) -> tuple[int, dict[str, Any]]:
    """Execute the deterministic inquiry triage, scoping, and CRM integration pipeline."""
    trace_id = str(uuid.uuid4())
    resolved_evidence_path = Path(
        evidence_log_path or os.getenv("EVIDENCE_LOG_PATH") or DEFAULT_EVIDENCE_LOG_PATH
    )

    # 1. Load raw input JSON
    if not input_path.exists():
        error_msg = f"Input file not found: {input_path}"
        append_evidence_record(
            evidence_log_path=resolved_evidence_path,
            inquiry_id=None,
            trace_id=trace_id,
            input_hash=compute_payload_hash({"input_path": str(input_path)}),
            validation_status="input_rejected",
            error_message=error_msg,
        )
        return 1, {"status": "error", "trace_id": trace_id, "errors": [error_msg]}

    try:
        raw_text = input_path.read_text(encoding="utf-8")
        raw_data: Any = json.loads(raw_text)
    except (OSError, json.JSONDecodeError) as exc:
        error_msg = f"Failed to read/parse JSON input: {exc}"
        append_evidence_record(
            evidence_log_path=resolved_evidence_path,
            inquiry_id=None,
            trace_id=trace_id,
            input_hash=compute_payload_hash({"input_path": str(input_path), "error": str(exc)}),
            validation_status="input_rejected",
            error_message=error_msg,
        )
        return 1, {"status": "error", "trace_id": trace_id, "errors": [error_msg]}

    input_hash = compute_payload_hash(raw_data)
    candidate_inquiry_id = raw_data.get("inquiry_id") if isinstance(raw_data, dict) else None
    inquiry_id_str = candidate_inquiry_id if isinstance(candidate_inquiry_id, str) else None

    # 2. Trust Boundary 1: Input Validation & Deduplication
    seen_ids = load_seen_inquiry_ids(resolved_evidence_path)
    is_valid_input, validated_inquiry, input_errors = validate_inquiry_payload(
        raw_data,
        seen_inquiry_ids=seen_ids,
    )
    if not is_valid_input or validated_inquiry is None:
        error_msg = "; ".join(input_errors)
        append_evidence_record(
            evidence_log_path=resolved_evidence_path,
            inquiry_id=inquiry_id_str,
            trace_id=trace_id,
            input_hash=input_hash,
            validation_status="input_rejected",
            error_message=error_msg,
        )
        return 1, {
            "status": "rejected_input",
            "inquiry_id": inquiry_id_str,
            "trace_id": trace_id,
            "errors": input_errors,
        }

    # 3. Trust Boundary 2: Bounded LLM Transformation (data-minimized)
    llm_ok, raw_llm_text, parsed_llm_obj, llm_error = transform_inquiry_with_llm(validated_inquiry)
    if not llm_ok or parsed_llm_obj is None:
        error_msg = llm_error or "LLM transformation failed."
        append_evidence_record(
            evidence_log_path=resolved_evidence_path,
            inquiry_id=validated_inquiry.inquiry_id,
            trace_id=trace_id,
            input_hash=input_hash,
            validation_status="llm_rejected",
            raw_llm_response=raw_llm_text,
            error_message=error_msg,
        )
        return 1, {
            "status": "rejected_llm",
            "inquiry_id": validated_inquiry.inquiry_id,
            "trace_id": trace_id,
            "errors": [error_msg],
        }

    # 4. Trust Boundary 3: Output Validation & Deterministic Enrichment
    is_valid_output, validated_llm_output, output_errors = validate_llm_output(parsed_llm_obj)

    if is_valid_output and validated_llm_output is not None:
        grounding_errors = _find_ungrounded_fields(
            stated_timeline=validated_llm_output.stated_timeline,
            stated_budget=validated_llm_output.stated_budget,
            subject=validated_inquiry.subject,
            body_text=validated_inquiry.body_text,
        )
        if grounding_errors:
            is_valid_output = False
            output_errors = [*output_errors, *grounding_errors]

    if not is_valid_output or validated_llm_output is None:
        error_msg = "; ".join(output_errors)
        append_evidence_record(
            evidence_log_path=resolved_evidence_path,
            inquiry_id=validated_inquiry.inquiry_id,
            trace_id=trace_id,
            input_hash=input_hash,
            validation_status="llm_rejected",
            raw_llm_response=raw_llm_text,
            error_message=error_msg,
        )
        return 1, {
            "status": "rejected_llm_output",
            "inquiry_id": validated_inquiry.inquiry_id,
            "trace_id": trace_id,
            "errors": output_errors,
        }

    crm_payload = build_crm_payload(
        inquiry=validated_inquiry,
        llm_output=validated_llm_output,
        trace_id=trace_id,
    )

    if dry_run:
        append_evidence_record(
            evidence_log_path=resolved_evidence_path,
            inquiry_id=validated_inquiry.inquiry_id,
            trace_id=trace_id,
            input_hash=input_hash,
            validation_status="passed_dry_run",
            raw_llm_response=raw_llm_text,
        )
        return 0, {
            "status": "dry_run_passed",
            "trace_id": trace_id,
            "crm_payload": crm_payload,
        }

    # 5. Trust Boundary 4: CRM API POST & Evidence Logging
    crm_ok, http_status, record_id, crm_error = post_lead_to_crm(crm_payload)
    if not crm_ok:
        append_evidence_record(
            evidence_log_path=resolved_evidence_path,
            inquiry_id=validated_inquiry.inquiry_id,
            trace_id=trace_id,
            input_hash=input_hash,
            validation_status="destination_failed",
            raw_llm_response=raw_llm_text,
            destination_http_status=http_status,
            error_message=crm_error,
        )
        return 1, {
            "status": "destination_failed",
            "inquiry_id": validated_inquiry.inquiry_id,
            "trace_id": trace_id,
            "http_status": http_status,
            "errors": [crm_error or "CRM POST failed."],
        }

    append_evidence_record(
        evidence_log_path=resolved_evidence_path,
        inquiry_id=validated_inquiry.inquiry_id,
        trace_id=trace_id,
        input_hash=input_hash,
        validation_status="passed",
        raw_llm_response=raw_llm_text,
        destination_http_status=http_status,
        destination_record_id=record_id,
    )
    return 0, {
        "status": "passed",
        "inquiry_id": validated_inquiry.inquiry_id,
        "trace_id": trace_id,
        "destination_http_status": http_status,
        "destination_record_id": record_id,
        "crm_payload": crm_payload,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run deterministic consulting inquiry triage and CRM integration."
    )
    parser.add_argument(
        "--input",
        required=True,
        type=Path,
        help="Path to inbound inquiry JSON file.",
    )
    parser.add_argument(
        "--evidence-log",
        type=Path,
        default=None,
        help="Optional override path for evidence JSONL log.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and transform without calling the destination CRM API.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    exit_code, result = run_pipeline(
        input_path=args.input,
        evidence_log_path=args.evidence_log,
        dry_run=args.dry_run,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())