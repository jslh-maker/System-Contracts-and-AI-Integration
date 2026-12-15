# Project 1: Consulting Inquiry Intake & Scoping Integration

An AI integration that receives inbound consulting inquiry payloads (JSON), validates them against a strict input contract, uses an LLM for a single bounded classification and summarization step, maps scope tiers deterministically to indicative value bands and staffing guidance, and delivers validated lead records to a Consulting Pipeline CRM API.

## System Flow & Trust Boundaries

```text
[Inbound Inquiry JSON]
        │
        ▼  <--- TRUST BOUNDARY 1: Untrusted External Input
┌──────────────────────────────┐
│ 1. Deterministic Validation  │  • Schema, types, ISO-8601, email format
│    & Deduplication Check     │  • Reject duplicate inquiry_id
└──────────────┬───────────────┘
               │ (Select only `company_name`, `subject`, and `body_text` (excluding `sender_email` and IDs))
               ▼  <--- TRUST BOUNDARY 2: Non-Deterministic LLM
┌──────────────────────────────┐
│ 2. LLM Transformation        │  • Classify service_category, urgency, scope_tier
│    (Single Bounded Call)     │  • Factual summary + explicit timeline/budget only
└──────────────┬───────────────┘
               │
               ▼  <--- TRUST BOUNDARY 3: Unverified LLM Output
┌──────────────────────────────┐
│ 3. Output Validation &       │  • Enforce strict JSON & allowed enums
│    Deterministic Enrichment  │  • Map scope_tier -> value band & resources
└──────────────┬───────────────┘
               │
               ▼  <--- TRUST BOUNDARY 4: External Destination API
┌──────────────────────────────┐
│ 4. CRM API POST & Evidence   │  • POST with Idempotency-Key + retry/error handling
│                              │  • Write audit record to logs/evidence.jsonl
└──────────────────────────────┘
```

## Measurable Success Criteria & Scope Limits

Success Criteria
100% Contract Enforcement: Invalid inputs and out-of-schema/out-of-enum LLM outputs are rejected before reaching the destination API.

Zero Numeric Hallucination: The LLM outputs only bounded categories and text explicitly grounded in the inquiry; all IDs, timestamps, pricing bands, and resource estimates are generated deterministically by Python code.

Full Failure Coverage: Cleanly handles and logs required failure modes (missing field, wrong type, malformed LLM JSON, missing LLM field, destination API error, duplicate inquiry_id).

End-to-End Traceability: Every run produces an evidence record linking inquiry_id, trace_id, validation outcome, and destination response.

Scope Limits
One direct LLM transformation (no autonomous agents, no MCP, no RAG).

Single-payload CLI execution using synthetic JSON inquiry fixtures (no live IMAP/Gmail server or multi-tenant UI).

Secrets managed exclusively via environment variables (.env).


## Repository Structure
See agents.md and contracts.md for full specifications, schemas, and examples.


## Setup & Usage (In Progress — Day 2)

python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
python src/integration.py --input examples/input_valid.json