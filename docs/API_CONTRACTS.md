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

| `GET /api/monitor` | Read-only health of every watched terms page, problems first: `checked_at`, `check_seconds`, `stale_seconds`, `stale` (IDs needing attention) and `services` (`id`, `name`, `kind`, `policy_url`, `fetch_status`, `state`, `last_success`, `last_attempt`, `seconds_since_success`, `seconds_since_attempt`, `grace_remaining_seconds`). `state` is `OK`, `PENDING` (not read yet), `FAILING` (latest read failed, the last good version still decides), `EXPIRED` (past the grace period), `UNREADABLE` (never read, reads failing) or `LATE` (no attempt for three check intervals plus 30 s). Seconds are computed on the server. |
| `GET /api/services`, `GET /api/services/{id}` | Monitored services; detail adds versions, full text, claims, changes, workflows and `reviews` (newest first: `version`, `action` `APPROVED` or `REVOKED`, `text`, `at`) |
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


## Integrations (proposed, off by default)

Three switches in the workspace env file, each a proposal awaiting the product owner's approval (`docs/ARCHITECTURE_DECISIONS.md`). With all three off, nothing below is active: no events are published, bearer tokens are refused on the dashboard API, `/api/notices*` answers 404, and `LIVE_ALERT_WEBHOOK` behaves as described above.

| Setting | Effect |
| --- | --- |
| `LIVE_EVENT_HUB=on` | Publish typed events to in-process subscribers and to `LIVE_WEBHOOKS`. `LIVE_ALERT_WEBHOOK` becomes a `work.held` subscriber (same body, now retried and logged). |
| `LIVE_WEBHOOKS=name\|https://url\|event1,event2\|secret;...` | Outgoing webhooks. Name: 1–40 of `a-z 0-9 - _`. Events: the types below, or `*` for all. Secret: at least 16 characters. `http://` only for this machine. |
| `LIVE_AUTOMATION_TOKENS=on` | Admins can create scoped bearer tokens (`POST /api/tokens`). |
| `LIVE_NOTICES=on` | The vendor-notice inbox. Optional `LIVE_NOTICE_SENDERS=service_id=domain,domain;...` for providers whose terms page isn't on their email domain; optional `LIVE_NOTICE_IMAP=imaps://user:password@host:993/INBOX` and `LIVE_NOTICE_IMAP_SECONDS` (default 300). |
| `LIVE_SMTP_URL`, `ELEVENLABS_API_KEY` | Read only to report `email.configured` and `voice.configured` here; used by the email and voice integrations. |

### Events

Every event is one envelope:

```json
{"id": "6f1c…", "type": "policy.changed", "workspace": "sandbox", "at": "2026-12-01T09:00:00.123456Z",
 "data": {"service": {"id": "codepilot", "name": "CodePilot"}, "...": "...", "text": "One sentence for people."},
 "link": "http://127.0.0.1:3000/#/sandbox/changes/42"}
```

`data` carries ids, names, counts, policy quotes and links, never document contents: keys named `content`, `body`, `document`, `document_text`, `previous_content`, `payload` or `sanitised` are dropped wherever they appear, strings are cut at 600 characters, lists at 50 items, an envelope at 32 KB. Every `data` has `text`, a sentence built from its own fields. `link` is a dashboard URL from `LIVE_DASHBOARD_URL`, or `null`.

| Type | When | `data` |
| --- | --- | --- |
| `policy.changed` | A new version of a provider's terms (not the first reading) | `service`, `change` {`id`, `version`, `previous_version`, `relevance`, `enforcement`, `reason`}, `what_changed` [{`dimension`, `topic`, `before`, `after`, `quotes`}], `status`, `held_tasks` |
| `policy.unreadable` | A read fails where the previous one didn't (once per outage) | `service`, `status` (the fetch error), `last_read`, `grace_seconds` |
| `work.held` | A policy change first holds work (the `LIVE_ALERT_WEBHOOK` message) | `provider`, `change` {…, `what_changed`}, `held_tasks` |
| `work.released` | Held tasks resumed (grouped per provider and change, every 2 seconds) | `provider`, `change` {`id`} or null, `released`, `tasks` (ids, at most 20) |
| `work.blocked` | Tasks blocked (grouped per provider and reason) | `provider`, `reason`, `blocked`, `tasks` |
| `review.needed` | A new version needs a reviewer, or an automation asked for a review | `service`, `version`, `change_id`, `reason` (`REVIEW_REQUESTED` when asked), `requested_by` (token name or null), `note` |
| `review.approved` | A reviewer approved, or terms that needed review meet the rule again | `service`, `version`, `origin` (the approval's origin, as in the service view: `ADMIN_REVIEW` or `AUTO`), `change_id` |
| `approval.withdrawn` | A reviewer withdrew an approval, or a rule change did | `service`, `version`, `by` (`reviewer` or `rule`), `rule_version` |
| `rule.changed` | A new rule version from the dashboard | `version`, `approvals_withdrawn`, `providers_approved`, `held_work_released` |
| `autopilot.blocked` | A Privacy Autopilot preview decided BLOCK (preview only) | `session`, `destination`, `agent`, `findings`, `by_category`, `enforcement: "preview"` |
| `notice.received` | A vendor notice was recorded | `notice_id`, `status`, `sender_domain`, `subject`, `service`, `effective_date`, `days_until`, `refresh`, `preview`, `links` {`total`, `refused`} |
| `test` | Only from `POST /api/integrations/test` | `target` |

**Webhook delivery.** `POST` with the envelope as compact JSON (`separators=(",", ":")`, UTF-8, keys in the order above), so a receiver that parses and re-serialises with `JSON.stringify` gets the same bytes. Headers: `X-Privora-Signature: sha256=<hex HMAC-SHA256 of the body with the webhook's secret>`, `X-Privora-Event`, `X-Privora-Event-Id` (the envelope's `id`; the same on every retry, for de-duplication), `X-Privora-Workspace`, `X-Privora-Attempt`. Up to 3 tries, 1 s then 4 s apart, on a network error, a timeout (5 s), `408`, `425`, `429` or `5xx`; any other status is final; redirects are not followed. Deliveries run beside the gateway and can't delay or change a decision. The `LIVE_ALERT_WEBHOOK` subscriber gets the original unsigned message body, with these headers minus the signature.

In-process: `privora.events.subscribe(handler)` receives every envelope (sync handlers run in a worker thread, async ones as tasks; what they raise is logged and ignored); `privora.events.publish(event_type, data)` never blocks or raises.

### Integrations API

| Method and path | Who | Purpose |
| --- | --- | --- |
| `GET /api/integrations` | admin session | `{"webhooks": [{"name", "host", "events", "signed", "last": {"at", "status", "error"} \| null}], "tokens": [{"id", "name", "scopes", "created_at", "last_used_at"}], "email": {"configured"}, "voice": {"configured"}, "deliveries": [{"id", "at", "event", "event_id", "target", "status", "http_status", "attempts", "error"}], "event_hub": {"enabled"}, "automation_tokens": {"enabled", "scopes"}, "notices": {"enabled", "imap"}}`. Webhook URLs and secrets are never returned. `deliveries`: newest 50; `status` is `PENDING`, `DELIVERED` or `FAILED`. |
| `POST /api/integrations/test {"target": name}` | admin session + mutation header | Sends a signed `test` event to that webhook now and waits for the outcome: `{"delivered", "status" (HTTP status or null), "error"}`. `404` unknown name, `409` hub off. |
| `GET /api/tokens` | admin session | Active tokens (no secrets). |
| `GET /api/tokens/uses?limit=&token=` | admin session | The token audit, newest first: `{"id", "at", "token_id", "token_name", "scope", "method", "path", "outcome" (ALLOWED or REFUSED), "detail"}`. |
| `POST /api/tokens {"name", "scopes"}` | admin session + mutation header | `{"id", "token", "name", "scopes", "created_at", "last_used_at", "note"}`. The token (`pvt_…`) is shown once and stored as a SHA-256 hash. `403` when tokens are off, `409` name in use, `422` bad name or scope, `429` more than 50 active. |
| `DELETE /api/tokens/{id}` | admin session + mutation header | Revoke. Refused from the next request on. `404` unknown or already revoked. |
| `POST /api/services/{id}/review-request {"note"?}` | admin, or token `review:request` | Publishes `review.needed` with `requested_by`. Changes nothing else. `{"requested", "service", "version", "status", "published"}`. |

**Automation tokens.** `Authorization: Bearer pvt_…` on the instance's own API. Scopes: `read` (every dashboard `GET` except `/api/integrations*` and `/api/tokens*`), `refresh` (`POST /api/services/{id}/refresh`, `POST /api/notices`), `review:request`, `tasks:cancel` (`POST /api/tasks/{id}/cancel`, `POST /api/changes/{id}/cancel-held`; the task's reason becomes `CANCELLED_BY_AUTOMATION`). No scope reaches reviews, revocations, rule changes, providers, the workload, Privacy Autopilot previews or token management: those answer `401`/`403` to a token. `/mcp/` accepts only actor tokens. `401` unknown or revoked token, `403` missing scope; both refusals of a known token are recorded in the audit with the token's name, as is every allowed use.

### Vendor notices

| Method and path | Who | Purpose |
| --- | --- | --- |
| `POST /api/notices {"sender", "subject"?, "body"?, "html"?, "received_at"?, "message_id"?}` | admin, or token `refresh` | Record and act on a notice (below). `body` up to 100,000 characters, `html` up to 300,000. A repeated `message_id` returns the first notice with `"duplicate": true`. |
| `GET /api/notices?limit=` | admin, or token `read` | Recent notices, newest first. |
| `GET /api/notices/upcoming` | admin, or token `read` | `{"upcoming": [{"notice_id", "service", "effective_date", "days_until", "effective_quote", "outcome", "problems", "changed", "affected", "preview_url", "summary", "link"}]}`: matched notices dated today or later, the newest per provider and date, soonest first. `outcome`: `WOULD_HOLD`, `WOULD_MEET_RULE`, `UNREADABLE` or `NOT_PREVIEWED`. |
| `GET /api/notices/{id}` | admin, or token `read` | One notice, with its stored `body` (the vendor's text, at most 20,000 characters). |

What a notice does, in order: match the sender's registrable domain to a watched provider (or `LIVE_NOTICE_SENDERS`; several matches need the email to name exactly one, else `AMBIGUOUS_SENDER`); read the effective date only from a sentence that says the terms take effect (`last updated` dates ignored; a date without a year is the next one); re-read the provider's configured page through the normal monitor (at most once per 30 seconds per provider); classify every link without fetching it (`CONFIGURED_PAGE`, `PREVIEW`, `SAME_DOMAIN_NOT_READ`, `REFUSED_OTHER_DOMAIN`, `REFUSED_NOT_HTTPS`, `REFUSED_FIXTURE`, `INVALID`, or `NOT_READ_UNMATCHED`); read at most one same-domain link whose path looks like terms through the hardened fetcher, limited to the provider's own registrable domain, and evaluate it against the current rule as a preview; publish `notice.received`. The response:

```json
{"id": "…", "status": "MATCHED", "service": {"id": "codepilot", "name": "CodePilot"}, "sender_domain": "codepilot.example",
 "effective_date": "2027-01-01", "days_until": 31, "effective_quote": "Our new terms take effect on January 1, 2027.",
 "links": [{"url": "https://codepilot.example/legal/privacy-2027", "host": "codepilot.example", "decision": "PREVIEW"}],
 "refresh": {"status": "OK", "version": 4, "changed": false, "change_id": null},
 "preview": {"url": "…", "status": "OK", "digest": "…", "outcome": "WOULD_HOLD", "rule_version": 1,
             "problems": [{"dimension": "training", "topic": "AI training", "result": "FAIL", "requires": "…", "says": "…", "quotes": ["…"]}],
             "changed": [{"dimension": "training", "topic": "AI training", "now": "…", "new": "…"}],
             "affected": [{"workflow": "riya-pr-review", "name": "Pull-request review", "actor": "riya", "actor_name": "Riya", "documents": ["…"]}],
             "note": "Preview only: …"},
 "summary": "From 1 January 2027, CodePilot's new terms would hold Riya's Pull-request review (AI training: may be used for training).",
 "candidates": [], "link": "http://127.0.0.1:3000/#/sandbox/services/codepilot", "source": "API", "submitted_by": "n8n gmail"}
```

A preview is stored only on the notice: no version, claim, approval or task changes, and the live decision is unaffected.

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
