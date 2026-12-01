# API contracts

Each workspace instance serves both interfaces. Locally: Sandbox on `127.0.0.1:8002`, Production on `127.0.0.1:8001`; the dashboard reaches them as `/api/ws/<workspace>/...`.

## MCP (`/mcp/`, Streamable HTTP)

Authenticate with `Authorization: Bearer <actor token>` (tokens in `secrets/<workspace>-actors.env`). The actor comes from the token, never from arguments. Clients send IDs only.

| Tool | Arguments | Returns |
| --- | --- | --- |
| `list_my_workflows` | none | The actor's workflows, each with its provider, operation and registered documents (ID, title, classification) |
| `submit_task` | `workflow_id`, `resource_id`, `client_task_id` | The task and its status. Idempotent: the same `client_task_id` from the same actor returns the existing task. Rejected if the workflow isn't the actor's or the document isn't in it. |
| `get_task_status` | `task_id` | Status, reason and, once delivered, the receiving service's result and `delivery` (below). Waiting is never reported as delivered. |
| `list_my_tasks` | `limit` (default 20) | The actor's recent tasks, each with `delivery` |
| `get_workload_session` | none | Whether the Sandbox workload is switched on (Sandbox only) |

Every task view (these tools and the dashboard's `/api/tasks`) carries `delivery`: `null` until the task is `DELIVERED`, then who actually processed the document, taken from the registry and the persisted receipt:

```json
{"provider": "Anthropic API", "handled_by": "Privora local stand-in", "left_this_machine": false}
```

`handled_by` is `"Privora local stand-in"` (a registry provider whose `receiver` is `"local"`, the default), `"fictional service (local)"` (Sandbox providers), `"Anthropic API"` (only when the receipt records a real API response; then `left_this_machine` is `true`) or `"Privora local stand-in (Anthropic unavailable)"` (an `"anthropic"` receiver that fell back).

Task statuses: `QUEUED`, `RUNNING`, `DELIVERED`, `WAITING_POLICY` (held; resumes on its own), `BLOCKED`, `EXPIRED`, `INTERRUPTED` (outcome uncertain after a crash; never resent), `FAILED`, `CANCELLED`.

### Rerouting to a pre-approved alternative (proposed, awaiting approval)

Only with `reroute = true` in the workspace registry. A held confidential task may move to one of its workflow's registered `alternatives` that the engine allows now; it is then `QUEUED` with reason `REROUTED`, and its events include one with status `REROUTED` whose first trace step is `{"check": "reroute", "from": "<provider id>", "to": "<provider id>", "held_reason": "...", ...}` followed by the alternative's decision trace. Every task view gains `rerouted_from` (`null`, or `{"id", "name"}` of the workflow's own provider when the task went elsewhere); `delivery.provider` and the receipt name the provider that actually received the work. `check_transfer` gains `would_reroute_to` (`null` or `{"id", "name"}`), still advisory.

## Dashboard API (`/api/...`)

Sign in with `POST /api/session {"secret": ...}` and header `X-Privora-Live: 1`; the session cookie is scoped to `/api/ws/<workspace>`. Every mutation also needs `X-Privora-Live: 1`.

| Method and path | Purpose |
| --- | --- |
| `GET /api/health` | Unauthenticated liveness: workspace ID and worker state |
| `GET /api/workspace` | Workspace settings and the current rule |
| `GET /api/overview` | Counts, providers with their readings, `sources` (document sources whose terms are watched), actors, workload state, latest change, waiting count |
| `GET /api/tasks?status=&provider=&actor=&classification=&change=&limit=&offset=` | Tasks, most recently updated first, with receipts. `X-Total-Count` gives the number of matches for paging; `change` is a policy change ID |
| `GET /api/tasks/{id}` | One task with its events and decision traces |
| `GET /api/events?after=&limit=` | Task events after an ID (drives the live traffic map) |
| `GET /api/activity?minutes=&provider=` | Decisions per minute for the last 5–180 minutes (`buckets`: `at`, `delivered`, `held`, `blocked`) and the policy changes observed in that window (`changes`) |
| `GET /api/services`, `GET /api/services/{id}` | Monitored services; detail adds versions, full text, claims, changes, workflows and `reviews` (newest first: `version`, `action` `APPROVED` or `REVOKED`, `text`, `at`). Every provider view also has `extended_dimensions` (below); detail adds `extended_claims` (same shape as `claims`, extended topics only). `dimensions` and `claims` list only the four original topics. |
| `GET /api/changes`, `GET /api/changes/{id}` | Observed policy changes (enabled services); detail adds passages, affected workflows, held tasks, `held_groups` (held tasks grouped by workflow and document with counts), trace |
| `GET /api/changes/{id}` (rerouting) | Also `rerouted`: tasks this change held that moved to an alternative, newest first, each `{"task", "at", "from", "to", "held_reason"}` |
| `POST /api/changes/{id}/cancel-held` | Cancel every task this change is holding, each like `POST /api/tasks/{id}/cancel`. Returns `{"cancelled": n}` |
| `GET /api/rules` | Rule versions, newest first: `version`, `summary`, `requirements`, `created_at`, `reason`, `created_by` (`config` or `dashboard`), `current` |
| `POST /api/rules {"training", "retention_max_days", "sharing", "human_review", "residency"?, "secondary_use"?, "deletion"?, "opt_out"?, "public_allowed"?, "summary"?, "reason"}` | Create the next rule version (values checked like the registry file's; `reason` 10–2000 characters). Earlier versions never change. Automatic approvals that no longer meet the new rule are withdrawn (reason `RULE_CHANGED`), reviewer approvals stay, and with automatic approval on, providers that now meet it are approved; held work is re-checked. Returns `version`, `approvals_withdrawn`, `providers_approved`, `held_work_released`. `409` if identical to the current version. |
| `GET /api/audit/export?format=csv` or `format=json` | Admin session. A download (`Content-Disposition: attachment; filename="privora-<workspace>-audit-<YYYY-MM-DD>.<format>"`) with one row per task, newest first, at most 10,000 (`X-Privora-Export-Truncated: true` when there were more). Columns: `task_id`, `created_at`, `updated_at`, `actor_id`, `actor_name`, `workflow_id`, `workflow_name`, `document_id`, `document_title`, `classification`, `provider_id`, `provider_name`, `policy_version`, `rule_version`, `status`, `decision`, `reason`, `delivered_at`, `handled_by` (times in ISO 8601 UTC). CSV is UTF-8 with a byte-order mark and CRLF line endings so Excel opens it cleanly; a cell starting with `=`, `+`, `-` or `@` is prefixed with `'` so it can't run as a formula. JSON is `{"workspace", "exported_at", "count", "limit", "truncated", "tasks"}`, and each task also has its `events` with their decision traces. |
| `POST /api/services/{id}/refresh` | Read a service's terms now |
| `POST /api/services/{id}/review {"version", "evidence"}` | Approve the current version with written evidence (at least 10 characters) |
| `POST /api/services/{id}/revoke {"reason"}` | Withdraw the approval of the current version (reason 10–2000 characters, recorded like a review). The service returns to `REVIEW_REQUIRED` with reason `APPROVAL_REVOKED`: confidential work to it waits again, public work and other services are unaffected. Versions with the same meaning are marked `REVOKED`, so the approval is not carried forward or re-approved automatically; a new review restores it. `409` when the current version is not approved. |
| `POST /api/providers {"address", "name"?, "exact"?}` | Production only. A homepage runs discovery: `status: "OK"` when Privora is sure and now tracks the chosen page, or `status: "NEEDS_CHOICE"` with the candidates and nothing tracked. A full page address, or `exact: true`, tracks that page. A tracked provider that can't be read is added with its fetch error as `status`. |
| `DELETE /api/providers/{id}` | Production only, dashboard-added providers only. Stops monitoring; history is kept and resumes if the address is added again. |
| `GET /api/services/{id}/suggestions` | Proposed, awaiting approval. Model suggestions for the current version's unclear wording: `available`, `reason` (why not, when off), `label`, `version`, `status` (`OK`, `REFUSED`, `INCOMPLETE`, `MALFORMED`, `UNAVAILABLE` or `null` before any request), `model`, `generated_at`, `suggestions` (each `dimension`, `label`, `reading`, `reading_text`, `quote`, `explanation`, `source: "MODEL_SUGGESTION"`, `quote_verified: true`) and `discarded` (how many were dropped: quote not in the text, unknown reading, or a topic that wasn't unclear). Never changes a claim or a decision. |
| `POST /api/services/{id}/suggestions` | Proposed, awaiting approval. Asks Claude once per version (then cached in memory) and returns the same shape. `409` when nothing is unclear or the terms haven't been read, `503` when the feature is off (`reading_suggestions`, `ANTHROPIC_API_KEY`, `anthropic` package). |
| `POST /api/tasks/{id}/cancel` | Cancel a queued or waiting task |
| `POST /api/workload/session`, `DELETE /api/workload/session` | Sandbox only: start or pause the employees' workload. Enforcement is always on. |
| `POST /api/sandbox/reset` | Sandbox only (403 elsewhere): cancel every held task with reason `SANDBOX_RESET` (tasks and events are kept), then re-read every service's terms. Returns `{"cancelled": n, "refreshed": {service: fetch status}}` |

### Extended policy topics (proposed, awaiting approval)

Residency, secondary use, deletion on request and opt-out scope are read from every version and shown, but enforced only when the current rule version lists accepted values for them, and a rule may list them only when the workspace has `extended_dimensions = true` (`GET /api/workspace` and `GET /api/overview` report the flag under `workspace`). Otherwise `POST /api/rules` with any of the four fields returns `422`.

Each provider view (`/api/overview`, `/api/services`, `/api/services/{id}`) carries:

```json
"extended_dimensions": [
  {"dimension": "residency", "label": "Data residency", "status": "RESOLVED", "value": "CUSTOMER_SELECTED,EU",
   "text": "stored and processed only in the region the customer selects or the EU/EEA",
   "quotes": ["..."], "ambiguous": [], "check": null, "enforced": false},
  {"dimension": "secondary_use", ...}, {"dimension": "deletion", ...}, {"dimension": "opt_out", ...}
]
```

`check` is `PASS`, `FAIL`, `AMBIGUOUS`, `MISSING` or `OVERRIDDEN` only when `enforced` is true. Values: `residency` a comma-joined set of `EU`, `UK`, `CH`, `EUROPE`, `US`, `CA`, `AU`, `IN`, `JP`, `SG`, `BR`, `KR`, `CUSTOMER_SELECTED`, or `GLOBAL`; `secondary_use` `NONE`, `WITH_CONSENT`, `AGGREGATED`, `PERMITTED`, `ADVERTISING`; `deletion` `VERIFIED`, `UNVERIFIED`, `NOT_COMMITTED`; `opt_out` `ACCOUNT`, `PER_USER`, `NONE`. A rule's `residency` requirement lists the accepted places (a reading passes when every place in it is listed); the others list accepted values. New hold reasons: `RESIDENCY_OUTSIDE_ALLOWED_REGIONS`, `SECONDARY_USE_ALLOWED`, `DELETION_COMMITMENT_MISSING`, `OPT_OUT_TOO_NARROW`, and `AMBIGUOUS_<TOPIC>` / `MISSING_<TOPIC>` as for the original topics. A change's `dimensions` include an extended topic only when it is enforced.

Errors are JSON `{"detail": "..."}` written for people: `401` sign in, `403` not allowed here, `404` not found, `409` conflict (for example already watching, or a review of an outdated version), `422` invalid input, `429` limit reached.

## Outgoing alert (optional)

With `LIVE_ALERT_WEBHOOK=https://...` in the workspace env file (`http://` is accepted only for this machine), Privora POSTs one JSON message the first time a policy change holds work: a new version of a provider's terms that is not approved (a first reading, an outage or a withdrawn approval is not announced). `LIVE_DASHBOARD_URL` (default `http://127.0.0.1:3000`) builds the link. The request has a 5-second timeout and is not retried; its failure is logged and never affects a decision. After a restart, changes that were already holding work are not announced again.

```json
{"event": "work_held", "workspace": "sandbox", "provider": {"id": "codepilot", "name": "CodePilot"},
 "change": {"id": 42, "version": 5, "previous_version": 4, "relevance": "RELEVANT", "reason": "POLICY_CONFLICTS_WITH_RULE",
            "what_changed": [{"topic": "AI training", "before": "...", "after": "..."}]},
 "held_tasks": 1, "link": "http://127.0.0.1:3000/#/sandbox/changes/42",
 "text": "Privora is holding 1 confidential task for CodePilot. AI training: ... → .... Review: http://127.0.0.1:3000/#/sandbox/changes/42"}
```

`text` makes the message readable as-is in chat tools that accept a `text` field (for example Slack incoming webhooks).

