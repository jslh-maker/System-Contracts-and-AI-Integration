# System Contracts: Consulting Inquiry Intake & Scoping Integration

## 1. Input Contract (Source -> Integration)

- **Source System:** Inbound Consulting Intake Payload (parsed email / web inquiry JSON).
- **Format / Transport:** UTF-8 JSON object loaded from input file or HTTP payload.
- **Deduplication Key:** `inquiry_id` (must be unique; previously processed `inquiry_id` values are rejected as duplicates).

### Required Fields
| Field | Type | Constraints |
| :--- | :--- | :--- |
| `inquiry_id` | `string` | Non-empty, trimmed, matches pattern `^INQ-\d{4}-\d{4,}$` |
| `received_at` | `string` | Valid ISO-8601 UTC timestamp (e.g., `2026-12-14T09:15:00Z`) |
| `sender_email` | `string` | Non-empty, valid email format (`user@domain.tld`) |
| `subject` | `string` | Non-empty, 3–200 characters |
| `body_text` | `string` | Non-empty, minimum 10 characters |

### Optional Fields
| Field | Type | Default | Constraints |
| :--- | :--- | :--- | :--- |
| `company_name` | `string \| null` | `null` | If provided, non-empty string up to 120 chars |
| `source_channel` | `string` | `"email"` | Allowed values: `"email"`, `"web_form"`, `"referral"` |

### Input Rejection Rules
Reject immediately (do not call LLM or Destination API) and return a structured validation error if:
1. Input is not valid JSON or not a JSON object.
2. Any required field is missing, `null`, or empty/whitespace-only.
3. Any field has an invalid data type or fails format constraints (e.g., invalid ISO timestamp or email).
4. `inquiry_id` already exists in the processed-records evidence log (duplicate source record).

### Example Valid Input (`examples/input_valid.json`)
```json
{
  "inquiry_id": "INQ-2026-0042",
  "received_at": "2026-12-14T09:15:00Z",
  "sender_email": "ops.lead@northwind-example.de",
  "company_name": "Northwind Logistics",
  "source_channel": "email",
  "subject": "Help automating client onboarding intake and status updates",
  "body_text": "Hi, we receive around 80 client onboarding requests a month via email and spreadsheets. Right now someone manually copies details into our tracker and drafts follow-ups. Could we get help scoping an automated workflow before Q2?"
}
```
## Example Invalid Input (examples/input_invalid.json)

```json
{
  "inquiry_id": "INQ-2026-0043",
  "received_at": "not-a-timestamp",
  "sender_email": "ops.lead@northwind-example.de",
  "subject": "",
  "body_text": "Short"
}
```
Why rejected: received_at is not ISO-8601, subject is empty, and body_text is under 10 characters.


## 2. LLM Contract (Integration -> LLM -> Integration)

Defined Task: Classify the consulting inquiry into a single primary service category, urgency level, and estimated scope tier; summarize the client's core need; and extract explicitly stated timelines or budgets without inventing figures.

Context Passed to LLM (Data Minimization & Privacy):

company_name (string — passed as "Not provided" if null)

subject (string)

body_text (string)

(Excluded intentionally: inquiry_id, sender_email, received_at — owned strictly by deterministic code; personal email addresses are never sent to the LLM.)

Required Output Format: Strict JSON object only (no markdown fences, no commentary) matching the schema below:

| Field | Type | Allowed Values / Constraints |
| :--- | :--- | :--- |
| `service_category` | `string` | One of: `"ai_strategy"`, `"workflow_automation"`, `"llm_integration"`, `"data_readiness"`, `"training_workshop"`, `"other"` |
| `urgency` | `string` | One of: `"low"`, `"medium"`, `"high"` |
| `estimated_scope_tier` | `string` | One of: `"small"`, `"medium"`, `"large"`, `"unknown"` |
| `problem_summary` | `string` | Factual summary of client request, 15–300 characters |
| `stated_timeline` | `string \| null` | Exact timeline phrase if explicitly stated in text; otherwise `null` |
| `stated_budget` | `string \| null` | Exact budget/amount phrase if explicitly stated in text; otherwise `null` |


Scope Tier Guidelines & Anti-Hallucination Rules
Scope tier definitions:

"small": Single workshop, advisory session, or narrow single-step workflow.

"medium": Multi-step integration, focused automation, or targeted pilot across a team.

"large": Broad cross-team transformation, complex multi-system rollout, or organization-wide program.

"unknown": Inquiry lacks enough detail to judge case size.

Company context rule: Use company_name only as supporting organizational context alongside the described request—never fabricate external company revenue, headcount, budgets, or timelines not supported by the inquiry text.

Fields LLM must not invent: Never fabricate inquiry_id, sender_email, company_name, received_at, stated_budget, stated_timeline, pricing estimates, or staffing counts. Use null when not explicitly stated in the input text, and "unknown" when scope cannot be judged.


## 3. Output Contract (Integration -> Destination System)

Destination System: Consulting Pipeline CRM API (POST /api/v1/leads).

Request Method & Headers: POST with Content-Type: application/json, Authorization: Bearer <CRM_API_KEY>, and Idempotency-Key: <inquiry_id>.

Required Output Fields

| Field | Type | Origin | Constraints / Allowed Values |
| :--- | :--- | :--- | :--- |
| `inquiry_id` | `string` | Deterministic (from Input) | Exact match to source `inquiry_id` |
| `trace_id` | `string` | Deterministic (generated) | UUIDv4 generated per pipeline execution |
| `received_at` | `string` | Deterministic (from Input) | Exact match to source `received_at` |
| `processed_at` | `string` | Deterministic (generated) | UTC ISO-8601 timestamp when validated |
| `sender_email` | `string` | Deterministic (from Input) | Exact match to source `sender_email` |
| `company_name` | `string` | Deterministic (from Input) | Source `company_name` or `"Unknown"` if `null` |
| `source_channel` | `string` | Deterministic (from Input) | `"email"`, `"web_form"`, or `"referral"` |
| `service_category` | `string` | LLM (validated) | Must match LLM allowed category enum |
| `urgency` | `string` | LLM (validated) | Must match `"low"`, `"medium"`, or `"high"` |
| `estimated_scope_tier` | `string` | LLM (validated) | Must match `"small"`, `"medium"`, `"large"`, or `"unknown"` |
| `indicative_value_band` | `string` | Deterministic (mapped from `estimated_scope_tier`) | Lookup band for the validated scope tier (e.g., `"EUR 15k-50k (indicative)"` or `"TBD - Discovery"`) |
| `suggested_resources` | `string` | Deterministic (mapped from `estimated_scope_tier`) | Lookup staffing/resource guidance for the validated scope tier |
| `problem_summary` | `string` | LLM (validated) | Non-empty string, 15–300 characters |
| `stated_timeline` | `string \| null` | LLM (validated) | String or `null` |
| `stated_budget` | `string \| null` | LLM (validated) | String or `null` |


## Example Valid Output (examples/output_record.json)

```json

{
  "inquiry_id": "INQ-2026-0042",
  "trace_id": "7f3c9a12-4b8e-4d1a-9c2e-8a1b2c3d4e5f",
  "received_at": "2026-12-14T09:15:00Z",
  "processed_at": "2026-12-14T09:16:04Z",
  "sender_email": "ops.lead@northwind-example.de",
  "company_name": "Northwind Logistics",
  "source_channel": "email",
  "service_category": "workflow_automation",
  "urgency": "medium",
  "estimated_scope_tier": "medium",
  "indicative_value_band": "EUR 15k-50k (indicative)",
  "suggested_resources": "1 Lead Consultant + 1 AI Engineer (4-8 weeks)",
  "problem_summary": "Client receives ~80 monthly onboarding requests via email and spreadsheets and wants help scoping an automated intake and status-tracking workflow.",
  "stated_timeline": "before Q2",
  "stated_budget": null
}
```

## Example Rejected Output (examples/output_rejected.json — Blocked Before Destination Call)

```json
{
  "service_category": "ai_agents",
  "urgency": "urgent",
  "estimated_scope_tier": "enterprise",
  "problem_summary": "Needs automation."
}
```

Why rejected: service_category ("ai_agents"), urgency ("urgent"), and estimated_scope_tier ("enterprise") are outside allowed enums, and required fields are missing. Blocked at output validation; never sent to Destination API.


## Traceability & Evidence Linking
Every run appends an audit record to logs/evidence.jsonl (and records processed inquiry_ids on success) linking:

inquiry_id (source record identifier)

trace_id (execution UUID)

Input hash, raw LLM response, validation status (passed | rejected), destination HTTP status code, and destination record ID.