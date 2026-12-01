# Architecture

Privora is an MCP gateway between AI agents and the services they send documents to. It reads each service's published terms, turns them into claims, and decides every transfer against the organization's rule before any document leaves.

```
AI agent (own bearer token) ──MCP Streamable HTTP──▶ Privora instance (one per workspace)
                                                       │  registry (TOML) → rule, actors, documents, workflows
                                                       │  monitor: fetch terms → claims → version → approval
                                                       │  engine: claims + rule → decision + trace
                                                       │  task queue: QUEUED → RUNNING → DELIVERED / WAITING_POLICY / BLOCKED
                                                       ├──MCP stdio──▶ document source (vault, or GitHub MCP)
                                                       └──MCP stdio──▶ receiving service → writes its own receipt
Provider's website ◀──hardened HTTPS fetch── monitor / discovery
Next.js dashboard ──/api/ws/<workspace>/*──▶ that workspace's instance
```

## One instance per workspace

The same code runs once per workspace (`production`, `sandbox`). Each instance has its own PostgreSQL database and role (`privora_<workspace>`), admin secret, MCP secret and agent tokens, written by `scripts/provision_workspace.py` to the git-ignored `.env.<workspace>` and `secrets/`. Nothing about approvals or audit is shared between workspaces.

`privora/registry.py` loads `workspaces/<workspace>.toml` (rule, actors, documents, workflows, providers, sources) and syncs it into the database at startup. Rule versions are immutable. In Production, providers can also be added from the dashboard (below).

## Reading terms

- `privora/live_fetch.py` fetches a page under every safety check: HTTPS on port 443, hosts limited to an allowlist (redirects re-checked), public IP addresses only (resolved once and pinned), robots.txt respected, 4 MB cap, no content encoding. `fetch_page` returns the raw page; `page_text` turns HTML into the text the reader sees.
- `privora/claims.py` is a deterministic reader. It finds sentences about four topics (AI training, retention, third-party sharing, human access), and turns each into a claim with the exact sentence as evidence. Wording it can't read with confidence becomes an unclear claim. The worst claim per topic wins; the meaning of a version is fingerprinted as `claims_digest`.
- `privora/policy_state.py` records each distinct text as a version. A version whose meaning equals the last approved one carries that approval forward. With `auto_authorize = true` (both workspaces) a version that meets every requirement is approved automatically; anything else waits for a reviewer, who approves it with written evidence. The rule is versioned: `POST /api/rules` creates the next version (earlier versions never change), approvals are brought in line at once (`apply_rule_change`) and held work is re-checked. The registry file supplies the starting rule; a higher version in the file wins over dashboard versions.
- `privora/discovery.py` (Production, Add a website) finds a provider's data terms from its homepage: links, legal and trust hubs, sitemaps and conventional paths within the company's own domain. Candidates rank by kind of document, then by what the reader finds. Privora tracks a page on its own only when it is sure; otherwise the administrator picks.

## Deciding and delivering

- `privora/engine.py` `evaluate_transfer` checks destination, source, classification, the public rule, freshness of the terms, approval, and each requirement, recording a step for each. Public work is decided before freshness, so it never waits on terms. Confidential work needs terms read successfully within the grace period (`stale_seconds`) that are approved and meet the rule; when a read fails, the last version read keeps deciding until the grace period runs out.
- `privora/tasks.py` holds the durable queue. An agent submits `(workflow, document, client_task_id)`; the task is idempotent per actor. The worker evaluates and, only after ALLOW, reads the document through the source MCP server and delivers it to the receiving service over MCP stdio. A task the rule doesn't allow waits as `WAITING_POLICY` and is re-evaluated after every read of the terms and every review; it resumes on its own. A task found `RUNNING` without a receipt after a restart becomes `INTERRUPTED` and is never resent.
- `privora/downstream.py` and `privora/processors.py` are the receiving services. Each writes its own receipt (request ID as primary key, byte count, input hash, result), and the dashboard shows deliveries only from receipts. A provider with `receiver = "anthropic"` gets a receiver that sends the already-allowed document to the Anthropic Messages API (`privora/anthropic_receiver.py`) and stores the response in the receipt; without a key, or when the call fails, the local processor does the work and the receipt says so. Every task view derives `delivery.handled_by` from the registry and that receipt.

## Dashboard and tools

- `privora/alerts.py` (optional, `LIVE_ALERT_WEBHOOK`) POSTs one message the first time a policy change holds work. It runs after the queue's transactions, fire-and-forget, so it can't change a decision.
- `privora/integrations/` (each part optional, set in the workspace env file) sends email (review requests, digests, blast-radius notices, weekly summary), speaks alerts through ElevenLabs, posts policy changes to Slack, exports an evidence pack and decision logs (JSON lines, OpenTelemetry), and serves read-only tools for a voice agent. It reads the dashboard's own read models and never changes a decision; it subscribes to the event hub through `_events.py`.
- `privora/app.py` serves the dashboard API (admin cookie per workspace; mutations also need `X-Privora-Live: 1`) and the MCP endpoint at `/mcp/` (bearer token per actor).
- `frontend/` is the Next.js dashboard. It proxies `/api/ws/<workspace>/*` to each instance. The live traffic map and per-minute chart are driven by persisted task events (`/api/events`, `/api/activity`), not timers.
- `policy_site/` is the independent Policy Sandbox website whose terms judges edit.
- `privora/workload.py` plays the Sandbox's eight employees as an ordinary MCP client.
- `start.cmd` / `scripts/start.ps1` set up and start the whole local stack.
