# agents.md — Project 1 Coding Agent Instructions

## 1. Project Purpose
Build a deterministic Python integration that receives an inbound consulting inquiry JSON payload, validates it against a strict input contract, calls an LLM for **one bounded classification and summarization transformation**, validates the LLM output against strict schemas and allowed enums, maps the validated scope tier deterministically to indicative value bands and resource guidance, and sends the validated record to a Consulting Pipeline CRM API (or safe mock endpoint) with full audit evidence.

## 2. Active Scope (In Scope)
- Single-inquiry CLI/script execution (`python -m src.integration --input <path>`).
- Deterministic input validation and `inquiry_id` deduplication check.
- Data-minimized LLM call passing only `company_name`, `subject`, and `body_text` (excluding `sender_email` and IDs)
- Strict output validation blocking malformed JSON, missing fields, or out-of-enum values before calling the destination API.
- Deterministic lookup mapping `estimated_scope_tier` -> `indicative_value_band` and `suggested_resources`.
- Destination HTTP `POST` integration with authentication header, idempotency key, timeout/retry handling, and error reporting.
- Append-only JSONL execution evidence logging (`logs/evidence.jsonl`).

## 3. Out of Scope (Strict Prohibitions)
- **Do NOT build autonomous agents** or multi-step agent loops.
- **Do NOT use MCP** (Model Context Protocol).
- **Do NOT build RAG** (vector databases, embeddings, or document retrieval).
- **Do NOT build live email polling** (IMAP/Gmail OAuth) or a multi-tenant web app/UI.
- **Do NOT let the LLM invent** `inquiry_id`, `sender_email`, `company_name`, `received_at`, pricing figures, or staffing numbers.
- **Do NOT add extra systems** before the core happy path and required failure cases pass end-to-end.

## 4. System Contracts
All code must strictly enforce the schemas, allowed enums, rejection rules, and traceability rules defined in `contracts.md`:
- **Input Contract:** Required fields (`inquiry_id`, `received_at`, `sender_email`, `subject`, `body_text`), optional fields (`company_name`, `source_channel`), and duplicate `inquiry_id` rejection.
- **LLM Contract:** Strict JSON output with `service_category`, `urgency`, `estimated_scope_tier`, `problem_summary`, `stated_timeline`, `stated_budget` (with non-null `stated_timeline` and `stated_budget` grounded in the inquiry text).
- **Output Contract:** Complete CRM payload combining deterministic input and mapped fields with validated LLM fields plus `trace_id` and `processed_at`.

## 5. Repository Map
```text
project-1/
├── README.md                          # Architecture, flow diagram, setup, and demo guide
├── agents.md                          # Instructions and guardrails for coding agents
├── contracts.md                       # Input, LLM, and Output system contracts
├── requirements.txt                   # Python dependencies
├── .env.example                       # Required environment variable names (no secrets)
├── mock_crm.py                        # Local dummy CRM HTTP server for POST & error simulation
├── ui_server.py                       # Optional local browser UI wrapper for single-payload testing
├── src/
│   ├── input_validation.py            # Schema, type, format, and deduplication checks
│   ├── llm_transform.py               # Prompt construction and LLM API client
│   ├── output_validation.py           # LLM response validation + deterministic scope mapping
│   ├── crm_client.py                  # Idempotent CRM HTTP client and append-only JSONL evidence logger
│   └── integration.py                 # End-to-end pipeline orchestration, grounding & destination POST
├── examples/
│   ├── input_valid.json               # Valid consulting inquiry fixture
│   ├── input_invalid.json             # Invalid input fixture (bad timestamp, empty subject)
│   ├── output_rejected.json           # Invalid LLM output blocked before destination call
│   ├── output_record.json             # Valid final destination payload fixture
│   ├── evidence_passed.json           # Sample passing run evidence record
│   ├── evidence_llm_rejected.json     # Sample LLM failure/rejection evidence record
│   └── evidence_destination_failed.json # Sample CRM 429/500 failure evidence record
├── tests/
│   └── test_pipeline.py               # Automated tests for happy path and failure cases
└── logs/                              # Runtime evidence (gitignored)
```

## 6. Commands to Run and Test

Install dependencies: pip install -r requirements.txt

Run happy path: python -m src.integration --input examples/input_valid.json

Run invalid input failure case: python -m src.integration --input examples/input_invalid.json

Run test suite: python -m pytest -v

## 7. Rules for Handling Secrets
Read all API keys and endpoint URLs from environment variables via .env.

Never hardcode secrets in source files, tests, logs, or examples/.

Keep .env in .gitignore and document only variable names in .env.example.

## 8. Rules for Changing Files
Never weaken validation rules in input_validation.py or output_validation.py to make a failing test pass.

Update contracts.md first if any field name, type, or allowed enum changes, then update code and fixtures to match.

Keep functions small, modular, and deterministic outside llm_transform.py.

## 9. Definition of Done
[x] All contracts in contracts.md are enforced in code.

[x] Happy path runs end-to-end and logs evidence (inquiry_id + trace_id).

[x] All required failure cases (missing required field, invalid type, invalid LLM JSON, missing LLM field, ungrounded timeline/budget, destination API failure, duplicate inquiry_id) are handled cleanly without sending invalid data to the destination.

[x] Automated tests in tests/ pass and README.md enables clean reproduction.