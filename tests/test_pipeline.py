from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.crm_client import append_evidence_record
from src.input_validation import load_seen_inquiry_ids, validate_inquiry_file, validate_inquiry_payload
from src.integration import run_pipeline
from src.llm_transform import build_minimized_llm_payload
from src.output_validation import build_crm_payload, validate_llm_output


def test_valid_input_fixture_passes() -> None:
    ok, inquiry, errors = validate_inquiry_file(Path("examples/input_valid.json"))
    assert ok is True
    assert inquiry is not None
    assert errors == []
    assert inquiry.inquiry_id == "INQ-2026-0042"


def test_invalid_input_fixture_rejected() -> None:
    ok, inquiry, errors = validate_inquiry_file(Path("examples/input_invalid.json"))
    assert ok is False
    assert inquiry is None
    assert len(errors) >= 3


def test_duplicate_inquiry_id_rejected(tmp_path: Path) -> None:
    log_path = tmp_path / "evidence.jsonl"
    append_evidence_record(
        evidence_log_path=log_path,
        inquiry_id="INQ-2026-0042",
        trace_id="trace-1",
        input_hash="hash-1",
        validation_status="passed",
        destination_http_status=201,
    )

    seen_ids = load_seen_inquiry_ids(log_path)
    raw_valid = json.loads(Path("examples/input_valid.json").read_text(encoding="utf-8"))
    ok, inquiry, errors = validate_inquiry_payload(raw_valid, seen_inquiry_ids=seen_ids)

    assert ok is False
    assert inquiry is None
    assert any("Duplicate inquiry_id" in err for err in errors)


def test_llm_payload_minimizes_pii() -> None:
    _, inquiry, _ = validate_inquiry_file(Path("examples/input_valid.json"))
    assert inquiry is not None

    minimized = build_minimized_llm_payload(inquiry)
    assert set(minimized.keys()) == {"company_name", "subject", "body_text"}
    assert "sender_email" not in minimized
    assert "inquiry_id" not in minimized
    assert "ops.lead@northwind-example.de" not in json.dumps(minimized)


def test_rejected_llm_output_fixture_blocked() -> None:
    raw_rejected = json.loads(Path("examples/output_rejected.json").read_text(encoding="utf-8"))
    ok, parsed, errors = validate_llm_output(raw_rejected)

    assert ok is False
    assert parsed is None
    assert len(errors) >= 3


def test_deterministic_scope_tier_enrichment() -> None:
    _, inquiry, _ = validate_inquiry_file(Path("examples/input_valid.json"))
    assert inquiry is not None

    ok, llm_out, _ = validate_llm_output(
        {
            "service_category": "workflow_automation",
            "urgency": "medium",
            "estimated_scope_tier": "medium",
            "problem_summary": "Automate monthly intake of 80 client onboarding requests and status tracking.",
            "stated_timeline": "before Q2",
            "stated_budget": None,
        }
    )
    assert ok is True and llm_out is not None

    crm_payload = build_crm_payload(
        inquiry=inquiry,
        llm_output=llm_out,
        trace_id="fixed-trace-id",
        processed_at="2026-12-14T09:15:12Z",
    )
    assert crm_payload["indicative_value_band"] == "EUR 15k-50k (indicative)"
    assert crm_payload["suggested_resources"] == "1 Lead Consultant + 1 AI Engineer (4-8 weeks)"
    assert crm_payload["sender_email"] == "ops.lead@northwind-example.de"


@patch("src.integration.post_lead_to_crm")
@patch("src.integration.transform_inquiry_with_llm")
def test_end_to_end_pipeline_happy_path_and_dedup(
    mock_llm: MagicMock,
    mock_crm: MagicMock,
    tmp_path: Path,
) -> None:
    log_path = tmp_path / "evidence.jsonl"
    valid_llm_json = {
        "service_category": "workflow_automation",
        "urgency": "medium",
        "estimated_scope_tier": "medium",
        "problem_summary": "Automate monthly intake of 80 client onboarding requests and status tracking.",
        "stated_timeline": "before Q2",
        "stated_budget": None,
    }
    mock_llm.return_value = (True, json.dumps(valid_llm_json), valid_llm_json, None)
    mock_crm.return_value = (True, 201, "crm_lead_99", None)

    code1, res1 = run_pipeline(Path("examples/input_valid.json"), evidence_log_path=log_path)
    assert code1 == 0
    assert res1["status"] == "passed"
    assert res1["destination_record_id"] == "crm_lead_99"

    # Re-running the same inquiry_id must be rejected before calling LLM or CRM again
    code2, res2 = run_pipeline(Path("examples/input_valid.json"), evidence_log_path=log_path)
    assert code2 == 1
    assert res2["status"] == "rejected_input"
    assert mock_llm.call_count == 1
    assert mock_crm.call_count == 1


@patch("src.integration.post_lead_to_crm")
@patch("src.integration.transform_inquiry_with_llm")
def test_end_to_end_blocks_invalid_llm_output_before_crm(
    mock_llm: MagicMock,
    mock_crm: MagicMock,
    tmp_path: Path,
) -> None:
    log_path = tmp_path / "evidence.jsonl"
    bad_llm_json = json.loads(Path("examples/output_rejected.json").read_text(encoding="utf-8"))
    mock_llm.return_value = (True, json.dumps(bad_llm_json), bad_llm_json, None)

    code, res = run_pipeline(Path("examples/input_valid.json"), evidence_log_path=log_path)
    assert code == 1
    assert res["status"] == "rejected_llm_output"
    mock_crm.assert_not_called()


@patch("src.integration.post_lead_to_crm")
@patch("src.integration.transform_inquiry_with_llm")
def test_end_to_end_malformed_llm_output_rejected(
    mock_llm: MagicMock,
    mock_crm: MagicMock,
    tmp_path: Path,
) -> None:
    log_path = tmp_path / "evidence.jsonl"
    mock_llm.return_value = (False, "{not valid json", None, "Invalid JSON from LLM")

    code, res = run_pipeline(Path("examples/input_valid.json"), evidence_log_path=log_path)
    assert code == 1
    assert res["status"] == "rejected_llm"
    mock_crm.assert_not_called()

    entries = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
    assert len(entries) == 1
    assert entries[0]["validation_status"] == "llm_rejected"
    assert entries[0]["raw_llm_response"] == "{not valid json"


@patch("src.integration.post_lead_to_crm")
@patch("src.integration.transform_inquiry_with_llm")
def test_end_to_end_rejects_ungrounded_timeline_and_budget(
    mock_llm: MagicMock,
    mock_crm: MagicMock,
    tmp_path: Path,
) -> None:
    log_path = tmp_path / "evidence.jsonl"
    ungrounded_llm_json = {
        "service_category": "workflow_automation",
        "urgency": "medium",
        "estimated_scope_tier": "medium",
        "problem_summary": "Automate monthly intake of 80 client onboarding requests and status tracking.",
        "stated_timeline": "next Monday",  # Not in input_valid.json ("before Q2" is)
        "stated_budget": "EUR 250k",  # Not in input_valid.json
    }
    mock_llm.return_value = (True, json.dumps(ungrounded_llm_json), ungrounded_llm_json, None)

    code, res = run_pipeline(Path("examples/input_valid.json"), evidence_log_path=log_path)
    assert code == 1
    assert res["status"] == "rejected_llm_output"
    assert any("stated_timeline" in err for err in res["errors"])
    assert any("stated_budget" in err for err in res["errors"])
    mock_crm.assert_not_called()


@patch("src.integration.post_lead_to_crm")
@patch("src.integration.transform_inquiry_with_llm")
def test_end_to_end_crm_500_or_429_marks_destination_failed(
    mock_llm: MagicMock,
    mock_crm: MagicMock,
    tmp_path: Path,
) -> None:
    log_path = tmp_path / "evidence.jsonl"
    valid_llm_json = {
        "service_category": "workflow_automation",
        "urgency": "medium",
        "estimated_scope_tier": "medium",
        "problem_summary": "Automate monthly intake of 80 client onboarding requests and status tracking.",
        "stated_timeline": "before Q2",
        "stated_budget": None,
    }
    mock_llm.return_value = (True, json.dumps(valid_llm_json), valid_llm_json, None)
    mock_crm.return_value = (False, 429, None, "CRM API returned HTTP 429: Too Many Requests")

    code, res = run_pipeline(Path("examples/input_valid.json"), evidence_log_path=log_path)
    assert code == 1
    assert res["status"] == "destination_failed"
    assert res["http_status"] == 429

    entries = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
    assert len(entries) == 1
    assert entries[0]["validation_status"] == "destination_failed"
    assert entries[0]["destination_http_status"] == 429