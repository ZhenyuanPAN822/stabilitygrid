# Local API

All endpoints are same-origin JSON endpoints served by `server.py`. Call `GET /api/session` once and send its `csrfToken` as `X-StabilityGrid-CSRF` on every `POST`, `PUT`, and `DELETE`. Mutation bodies must use `Content-Type: application/json`.

## System and fixtures

- `GET /api/session` - per-process CSRF token for mutation requests.

- `GET /api/health` — engine and fixture status.
- `GET /api/fixtures` — fixture catalog.
- `GET /api/fixtures/{id}` — returns `institutionsCsv`, `exposuresCsv`, and parsed `scenario`.

## Analysis

`POST /api/analyze`

```json
{
  "taskId": "optional-task-id",
  "sourceName": "Regional field",
  "institutionsCsv": "id,name,type,...",
  "exposuresCsv": "lender_id,borrower_id,amount,...",
  "scenario": {"name": "Compound shock"},
  "scenarioOverrides": {"severity": 1.25}
}
```

Returns:

- `imported`: canonical nodes, edges, scenario, and data-quality warnings;
- `result`: system summary, institution states, cascade timeline, network metrics, fire-sale solver status, and explicit `cascade_converged`, `cascade_truncated`, and `unprocessed_defaults` fields;
- `reverse_stress`: bounded grid search plus a local bisection boundary, including `grid_resolution`, `sampled_breach_intervals`, and `non_monotonic`;
- `system_action_plan`: prioritized accountable actions;
- `decision_record`: immutable assumption and decision snapshot.

`POST /api/export` accepts `{ "analysis": <completed analysis> }` and returns Markdown plus the deterministic record.

## Local task history

- `POST /api/tasks` with `{ "name": "...", "bundle": {} }`;
- `GET /api/tasks`;
- `GET /api/tasks/{id}`;
- `PUT /api/tasks/{id}` with optional `name`, `state`, `bundle`, or `error`;
- `DELETE /api/tasks/{id}`.

Credentials and token-like keys are recursively removed before persistence.

## Provider validation

`POST /api/provider/test`

```json
{
  "provider": {
    "adapter": "openai",
    "baseUrl": "mock://stabilitygrid",
    "apiKey": "mock",
    "model": "stabilitygrid-mock"
  }
}
```

Adapters: `openai`, `anthropic`, and `gemini`. OpenAI-compatible providers share the `openai` adapter. Redirect responses are rejected rather than followed.

## AI explanation jobs

First preview the exact disclosure boundary with `POST /api/ai/preview`:

```json
{
  "taskId": "optional-completed-task-id",
  "analysis": {"result": {}, "reverse_stress": {}, "system_action_plan": {}},
  "qualitativeNotes": ["Source-labeled operator note"]
}
```

The response contains `evidence`, `fingerprint`, and `disclosure`. Raw imported rows, bilateral edges, CSV notes, raw warning text, files, history, and credentials are excluded. Data-quality warnings are represented only by non-identifying categories and counts.

`POST /api/ai/jobs`

```json
{
  "taskId": "optional-task-id",
  "provider": {"adapter": "openai", "baseUrl": "mock://stabilitygrid", "apiKey": "mock", "model": "stabilitygrid-mock"},
  "analysis": {"result": {}, "reverse_stress": {}, "system_action_plan": {}},
  "qualitativeNotes": ["Source-labeled operator note"],
  "consent": true,
  "evidenceFingerprint": "sha256-from-preview"
}
```

Returns `202` and a job with `state`, `progress`, and `phase`. Network providers require explicit consent and a fingerprint matching the current preview. Mock jobs do not leave the machine and may omit consent.

- `GET /api/ai/jobs/{id}` polls the job;
- `DELETE /api/ai/jobs/{id}` cancels result adoption;
- `GET /api/ai/jobs` lists in-process jobs.

Terminal states are `COMPLETE`, `FAILED`, and `CANCELLED`. A complete job includes the original bounded JSON text, its normalized allowlisted rendering object, model, mock flag, and provider-reported usage. A non-JSON or non-object provider response fails with `bad_response`.

## Errors

Errors use:

```json
{"error":{"type":"analysis","message":"..."}}
```

Relevant types include `analysis`, `bad_request`, `not_found`, `invalid_key`, `balance`, `rate_limit`, `model_unavailable`, `timeout`, `network`, `security`, `bad_response`, and `upstream_error`.
