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
| `GET /api/services`, `GET /api/services/{id}` | Monitored services; detail adds versions, full text, claims, changes, workflows and `reviews` (newest first: `version`, `action` `APPROVED` or `REVOKED`, `text`, `at`) |
| `GET /api/changes`, `GET /api/changes/{id}` | Observed policy changes (enabled services); detail adds passages, affected workflows, held tasks, `held_groups` (held tasks grouped by workflow and document with counts), trace |
| `POST /api/changes/{id}/cancel-held` | Cancel every task this change is holding, each like `POST /api/tasks/{id}/cancel`. Returns `{"cancelled": n}` |
| `GET /api/rules` | Rule versions, newest first: `version`, `summary`, `requirements`, `created_at`, `reason`, `created_by` (`config` or `dashboard`), `current` |
| `POST /api/rules {"training", "retention_max_days", "sharing", "human_review", "public_allowed"?, "summary"?, "reason"}` | Create the next rule version (values checked like the registry file's; `reason` 10–2000 characters). Earlier versions never change. Automatic approvals that no longer meet the new rule are withdrawn (reason `RULE_CHANGED`), reviewer approvals stay, and with automatic approval on, providers that now meet it are approved; held work is re-checked. Returns `version`, `approvals_withdrawn`, `providers_approved`, `held_work_released`. `409` if identical to the current version. |
| `GET /api/audit/export?format=csv` or `format=json` | Admin session. A download (`Content-Disposition: attachment; filename="privora-<workspace>-audit-<YYYY-MM-DD>.<format>"`) with one row per task, newest first, at most 10,000 (`X-Privora-Export-Truncated: true` when there were more). Columns: `task_id`, `created_at`, `updated_at`, `actor_id`, `actor_name`, `workflow_id`, `workflow_name`, `document_id`, `document_title`, `classification`, `provider_id`, `provider_name`, `policy_version`, `rule_version`, `status`, `decision`, `reason`, `delivered_at`, `handled_by` (times in ISO 8601 UTC). CSV is UTF-8 with a byte-order mark and CRLF line endings so Excel opens it cleanly; a cell starting with `=`, `+`, `-` or `@` is prefixed with `'` so it can't run as a formula. JSON is `{"workspace", "exported_at", "count", "limit", "truncated", "tasks"}`, and each task also has its `events` with their decision traces. |
| `POST /api/services/{id}/refresh` | Read a service's terms now |
| `POST /api/services/{id}/review {"version", "evidence"}` | Approve the current version with written evidence (at least 10 characters) |
| `POST /api/services/{id}/revoke {"reason"}` | Withdraw the approval of the current version (reason 10–2000 characters, recorded like a review). The service returns to `REVIEW_REQUIRED` with reason `APPROVAL_REVOKED`: confidential work to it waits again, public work and other services are unaffected. Versions with the same meaning are marked `REVOKED`, so the approval is not carried forward or re-approved automatically; a new review restores it. `409` when the current version is not approved. |
| `POST /api/providers {"address", "name"?, "exact"?}` | Production only. A homepage runs discovery: `status: "OK"` when Privora is sure and now tracks the chosen page, or `status: "NEEDS_CHOICE"` with the candidates and nothing tracked. A full page address, or `exact: true`, tracks that page. A tracked provider that can't be read is added with its fetch error as `status`. |
| `DELETE /api/providers/{id}` | Production only, dashboard-added providers only. Stops monitoring; history is kept and resumes if the address is added again. |
| `POST /api/tasks/{id}/cancel` | Cancel a queued or waiting task |
| `POST /api/workload/session`, `DELETE /api/workload/session` | Sandbox only: start or pause the employees' workload. Enforcement is always on. |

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


## Outgoing integrations (`privora/integrations/`)

Each integration is off until its settings are in the workspace env file (see `.env.live.example`). Admin routes use the dashboard session; `POST` routes also need `X-Privora-Live: 1`. None of them can approve or release anything.

| Method and path | Purpose |
| --- | --- |
| `GET /api/integrations/email` | Email settings (addresses, schedule, what is missing) and the last 50 sends with status. Never the SMTP password. |
| `POST /api/integrations/email/{test,digest,weekly}` | Send now. `409` when email is off (names the missing settings), `502` when sending failed (reason without credentials). |
| `POST /api/integrations/email/review-request {"change_id"}` | Ask the owners (`LIVE_EMAIL_TO`) to review a change: what changed with the published wording, held work by document and person, the change page's link. |
| `POST /api/integrations/email/blast-notice {"change_id"}` | "Your documents went to a service whose terms changed": documents and delivery counts under the replaced version, to the owners and to each person in `LIVE_EMAIL_PEOPLE` (their documents only). Returns `[]` when nothing left under that version. |
| `GET /api/integrations/voice?limit=` | `configured`, `missing`, and recent spoken alerts (`id`, `kind`, `at`, `text`, `link`): `change-<id>` for policy changes, `event-<id>` for other hub events. |
| `GET /api/integrations/voice/brief` | A spoken overview of at most 55 words (about 20 seconds): `id`, `text`, `words`. |
| `GET /api/integrations/voice/audio/{clip}` | `audio/mpeg` from ElevenLabs, cached per sentence. `404` unknown clip, `409` no `ELEVENLABS_API_KEY`, `502`/`503` ElevenLabs failed or rate-limited. |
| `GET /api/integrations/slack`, `POST /api/integrations/slack/post {"change_id"}` | Slack status and recorded clicks; post a change now. |
| `POST /api/integrations/slack/actions` | Slack's interactivity request URL. No session: Slack's request signature is required. |
| `GET /api/integrations/exports` | Decision-log exporter status (file, OTLP endpoint, counts, last error). |
| `GET /api/integrations/exports/evidence-pack` | Zip: `INDEX.md`, `rules.json`, `approvals.json`, `policy_versions.json`, `policy_changes.json`, `audit.csv`, `VERIFICATION.md`, `manifest.json` (SHA-256 of each file). |
| `GET /api/voice-agent/tools`, `POST /api/voice-agent/tools/{tool}` | Read-only tools for a voice agent, `Authorization: Bearer <LIVE_VOICE_AGENT_TOKEN>` (proposed; 404 without the setting). Body: optional `service`, `person`, `document`, `task_id`, `action`. Each answer has `say`, `data` and usually `link`. |

Decision-log lines (`LIVE_DECISION_LOG`, and OTLP log records with the same fields as `privora.*` attributes): `time`, `event_id`, `task_id`, `status`, `decision`, `reason`, `workspace`, `actor_id`, `workflow_id`, `resource_id`, `classification`, `provider_id`, `policy_change_id`, `policy_version`, `rule_version`, `failed_checks`.
