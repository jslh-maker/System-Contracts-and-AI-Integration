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

### Success Criteria
- **100% Contract Enforcement:** Invalid inputs and out-of-schema/out-of-enum LLM outputs (including ungrounded `stated_timeline` or `stated_budget` values) are rejected before reaching the destination API.
- **Zero Numeric Hallucination:** The LLM outputs only bounded categories and text explicitly grounded in the inquiry; all IDs, timestamps, pricing bands (`EUR`), and resource estimates are generated deterministically by Python code.
- **Full Failure Coverage:** Cleanly handles and logs required failure modes (missing field, wrong type, malformed LLM JSON, missing or ungrounded LLM field, destination API error such as `429`/`500`, duplicate `inquiry_id`).
- **End-to-End Traceability:** Every run produces an evidence record linking `inquiry_id`, `trace_id`, validation outcome, and destination response.

### Scope Limits
- One direct LLM transformation (no autonomous agents, no MCP, no RAG).
- Single-payload CLI execution using synthetic JSON inquiry fixtures (no live IMAP/Gmail server or multi-tenant UI).
- Secrets managed exclusively via environment variables (`.env`).

## Repository Structure

- `src/input_validation.py` — Input contract validation and deduplication check
- `src/llm_transform.py` — PII-minimized LLM transformation client
- `src/output_validation.py` — Output enum validation and deterministic CRM mapping
- `src/crm_client.py` — Idempotent CRM HTTP client and append-only JSONL evidence logger
- `src/integration.py` — CLI pipeline orchestrator and grounding checks
- `mock_crm.py` — Local dummy CRM HTTP server for end-to-end `POST` and error (`429`/`500`/`502`/`503`) simulation
- `ui_server.py` — Local browser UI server for interactive pipeline testing
- `tests/test_pipeline.py` — Pytest suite covering validation, PII minimization, grounding, enrichment, and failure modes
- `examples/` — Sample valid/invalid inputs, expected output record (`output_record.json`), and example evidence records (`evidence_passed.json`, `evidence_llm_rejected.json`, `evidence_destination_failed.json`)
- `contracts.md` & `agents.md` — System contract and agent boundary specifications

## Setup (Clean Virtual Environment)

1. Create and activate a dedicated virtual environment (tested with Python 3.11.18 in `bootcamp_env`):
   - **Git Bash (Windows):**
     ```bash
     python -m venv .venv
     source .venv/Scripts/activate
     ```
   - **PowerShell (Windows):**
     ```powershell
     python -m venv .venv
     .\.venv\Scripts\Activate.ps1
     ```
   - **macOS / Linux:**
     ```bash
     python3 -m venv .venv
     source .venv/bin/activate
     ```
2. Install project dependencies:
   ```bash
   pip install -r requirements.txt
   ```

## Usage

### CLI Pipeline
Run a dry run without calling the CRM endpoint:
```bash
python -m src.integration --input examples/input_valid.json --dry-run
```

### Browser UI (Optional)
Launch the local web interface to test payloads and inspect contract outputs visually:
```bash
python ui_server.py
```
Opens `[http://127.0.0.1:8080](http://127.0.0.1:8080)` automatically. Keep **Dry Run** checked to skip the CRM POST, or start `python mock_crm.py` in a second terminal and uncheck **Dry Run** for a full simulated upload.

### Live CRM Run & Error Simulation
1. Start the mock CRM server in one terminal:
   ```bash
   python mock_crm.py
   ```
2. Run the pipeline against a valid inquiry without `--dry-run`:
   ```bash
   python -m src.integration --input examples/input_valid.json
   ```
3. To test CRM error handling (`429`, `500`, `502`, `503`), send an `X-Mock-Status` header or append `?mock_status=429` (or `?mock_status=500`) to the `mock_crm.py` URL.

### Running Tests & Sample Artifacts
- Run the test suite:
  ```bash
  python -m pytest -v
  ```
- Inspect static sample artifacts in `examples/` (`output_record.json`, `evidence_passed.json`, `evidence_llm_rejected.json`, `evidence_destination_failed.json`), while live execution logs are appended to `logs/evidence.jsonl`.