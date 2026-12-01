# Architecture decisions

## Retire the Demo pipeline · Approved 2026-11-29

- Remove the separate Demo backend (`privora/api.py`, the Demo gateway, the synthetic documents server, the unvalidated `fetch_policy`, and `verify_demo`). It duplicated the gateway with weaker checks (plain HTTP, no allowlist, unauthenticated MCP), which conflicts with running one policy engine everywhere. Isolated environments are now separate Live instances with their own database and credentials.
- Remove the unprotected synthetic comparison receiver and its dashboard panel, which supersedes that part of "Always-on transfer protection" below.
- Shared MCP client helpers move to `privora/mcp_common.py`. Existing tables, including the Demo-era `documents` and `policy_reviews`, stay in place; any schema removal needs its own approved migration.
- Rename the remaining identifiers from the project's earlier name (database, role, Compose and CI names) to Privora.

## Phase 2 · Approved 2026-11-24

- Run Demo and Live as two processes from one codebase, with separate PostgreSQL databases and scoped roles, settings, and loopback endpoints. Keep the existing SDK, Streamable HTTP gateway, and deterministic engine. Compared with row partitioning, the database boundary lowers reset and query leakage risk. Separate PostgreSQL servers add setup overhead.
- Use direct HTTPS observation and pinned Open Terms Archive release datasets. Only direct observations affect enforcement. Use additive migrations and schedule checks in the Live instance. Collection APIs and a separate queue can be revisited when needed.
- Use the official GitHub MCP server over private stdio with read-only file access and an explicit repository and resource allowlist. Send approved content to a local controlled analyzer. The hosted connector would simplify setup but give the gateway less control over the connector process.
- Live begins without inherited approvals. Session-authenticated Live dashboard operations and separately authenticated MCP requests use distinct credentials. LLM assistance receives public policy excerpts and cannot decide transfers.

Approval was provided in the project conversation following the Phase 2 proposal.

## Phase 3 · Approved 2026-11-24

- Bind a separate fictional, monitored analyzer destination to the existing local analyzer MCP process. Keep the original destination and transport for compatibility. This separates GitHub source terms from destination terms without adding another analyzer.
- On a relevant or ambiguous observed change, invalidate confidential approval transactionally. Carry approval forward only for narrowly recognized cosmetic edits. Distinguish policy drift from administrator review, and keep eligible public paths available when only confidential terms are in question.
- Use a controlled public HTTPS fixture when available. Otherwise permit one operator-configured loopback HTTPS policy path with a dedicated trust certificate and no redirects. Keep the public-source SSRF boundary.
- Store explicit Live workflow bindings and provenance links with an additive migration. Compute blast radius on demand using the existing deterministic gate and persisted audit. Keep historical records intact and label earlier deliveries as review candidates.

The user explicitly approved these four decisions in the project conversation.

## Investigation UI · Approved

- Render the network from stored workflow bindings and use the existing deterministic evaluator for a read-only decision snapshot in the authenticated Live dashboard response. Keep authorization decisions, recorded events, and analyzer delivery separate.
- Share the investigation shell across environments. Demo uses its synthetic fixture paths and real gateway outcomes. Live impact remains change-scoped and uses the existing impact API.

## Always-on transfer protection · Approved

- Add an opt-in, single-worker Live queue for explicitly allowlisted synthetic resource IDs bound to the controlled analyzer. Queue items enter the same locked per-document evaluator and forwarding path as direct MCP calls. An item admitted before observation commits may complete.
- Persist session, job and item IDs in Live storage. Receiver bytes are nullable on older receipts. Restart reconciliation uses the original request ID and never resends a claimed item with an uncertain outcome.
- During a protected session, observe only the dedicated fictional HTTPS fixture at the shorter cadence. Keep the existing HTTPS validation, approval rules, and ordinary source schedule. Use authenticated polling for UI progress.
- Keep the unprotected comparison in a standalone loopback process with internally generated data. It has no Live inputs, connector, database or forwarding endpoint. Chunked transfer and partial-file staging are outside this design.

## One-click protected rehearsal

- Enable the launcher only in the opt-in Live rehearsal configuration with a designated, allowlisted confidential fixture and a bounded batch.
- Use the existing admin mutation boundary to start the rehearsal. Use the separately authenticated loopback MCP endpoint to submit the server-configured job. Keep the MCP credential server-side and derive the job ID from the active session for retries.
- Keep the existing HTTPS observer, per-document authorization, receipt model, and separate Live database. Browser progress reads use the existing authenticated protection snapshot.

- Dashboard-launched synthetic batches hold unclaimed files during policy conflict or observation failure. After a fresh HTTPS observation of the same source and exact reviewed starting content, only the synthetic batch can use its starting approval. The per-file decision still checks source approval and organization rules. The persisted service approval and ordinary Live MCP behavior are unchanged.

## Three-lane rehearsal · Approved

- Provision Analyzer B as an independent monitored service with a separate loopback HTTPS policy. Reuse the controlled receiver code with its identity pinned by the gateway at process launch. Persist receiver identity for new receipts and leave older receipts intact.
- Use an additive Live queue migration for lane, destination, and starting revision. An authenticated admin launch uses a session-scoped token to submit all three configured lanes atomically through MCP. The single worker interleaves whole files and skips a held lane while the other lanes remain eligible.
- Aggregate incident evidence by observed change, persisted lane, and identified receiver receipt. Report waiting holds separately from explicit gateway denials. Count post-observation deliveries only when receipts confirm them.

## Providers added from the dashboard · Approved 2026-11-30

- Requested by the product owner: Production starts with no providers, and an administrator adds any provider by entering the address of its published terms in the dashboard. The registry file can still define providers; those carry workflows and cannot be removed from the dashboard.
- An added provider is an ordinary `services` row with a `live_sources` URL; no schema change. Removing one sets `services.enabled = false`, which stops monitoring and keeps its versions, changes and reviews. Adding the same address again resumes that history.
- Fetch boundary: a dashboard-added provider is fetched from its own host only (HTTPS, port 443, no credentials, no IP literal or localhost), with the existing public-IP pinning, robots.txt check, size limit and off-host redirect refusal. The registry's `LIVE_POLICY_HOSTS` allowlist is not widened. Adding is an authenticated admin mutation, available only in a `production` workspace, and capped at 60 providers.
- Added providers have no workflows, so no work is sent to them until a workflow is configured. Their versions still need a reviewer's approval; nothing is approved automatically in Production.

## Finding a provider's terms from its website · Approved 2026-11-30

- Requested by the product owner: an administrator enters only a provider's website. `privora/discovery.py` collects candidate pages from the homepage's links, up to four legal or trust hub pages, the sitemaps named in robots.txt and a few conventional paths, then reads the ten most promising.
- Pages are ranked by kind first (data processing, business, API and AI-data terms; then trust pages; then general privacy policies and terms; consumer documents last), then by what the claims reader finds in them. Editorial pages and policies for other audiences (applicants, staff, suppliers) are excluded; language copies collapse to one.
- Privora tracks a page on its own only when it is sure: the best page is a data processing, business, API or AI-data document that clearly states at least one of the four topics. Otherwise it tracks nothing and returns the candidates with what each says, and the administrator picks one or pastes the exact address. A full page address is tracked as given.
- Every request goes through the hardened fetcher. Discovery is scoped to the company's registrable domain and its subdomains (shared hosting suffixes excluded), plus the domain the homepage redirects to. robots.txt redirects may be followed across domains to read the robots file only. An added provider is monitored within its own registrable domain.
- No schema change: the discovery result is returned to the dashboard, not stored.

## Unreadable terms keep the last decision for a grace period · Approved 2026-11-30

- Requested by the product owner: when a provider's terms can't be read (site down, robots.txt, network), Privora keeps deciding on the last version it read successfully instead of holding confidential work at once. Approved work keeps flowing; work held by the rule stays held for its original reason.
- Bounded by the workspace's `stale_seconds` (Production 2 hours, Sandbox 5 minutes): once the last successful read is older than that, confidential work waits (`POLICY_UNAVAILABLE`) until the terms are read again, so a provider can't change its terms behind an outage indefinitely. Public work is never affected. Set `stale_seconds` higher to lengthen the grace period.
- The decision trace states which version decided, when it was read, and that the latest read failed.

## Production can send work · Approved 2026-11-30

- Requested by the product owner: Production gets a real send path instead of monitoring only. `workspaces/production.toml` adds a vault document source (`workspaces/production/vault/`, five sample documents, public and confidential), Anthropic API as a registered provider with code review, contract review and summary workflows, and a `claude-code` actor whose token `start.cmd` provisions and prints as a `claude mcp add` command.
- Until an Anthropic API key is configured, delivery goes to Privora's local stand-in receiving service; the provider's description says so. A real Anthropic receiver is a separate, later change.
- Anthropic's terms are not approved automatically: confidential work waits until a reviewer approves the current version with evidence. Public work is delivered.
- The Overview shows the gateway animation only in the Sandbox; Production keeps the policy board.

## Public Policy Sandbox site · Approved 2026-12-01

- Requested by the product owner: the Policy Sandbox site can run publicly on Render (`render.yaml`, `policy_site/requirements.txt`) so judges edit the fictional providers' terms from their own devices. Privora itself stays on the demo laptop.
- `PRIVORA_POLICY_SITE` (set by the launchers from `POLICY_SITE_URL` in `secrets/policy-site.env`) moves only Sandbox providers marked `fixture = true` with a local `/p/<slug>/privacy` address to the same path on the public site, and clears `fixture`, so they are fetched like any real provider: HTTPS, public address, robots.txt, and the host added to the allowlist by provisioning. The address must be a public `https://` origin. Without the setting nothing changes; removing it switches back to the local site.
- Render's free tier has no persistent disk: edits reset to the baseline terms when the service restarts.

## Reviewers can withdraw an approval · Requested 2026-12-01

- Requested by the product owner in the backend task brief: `POST /api/services/{id}/revoke` with a written reason, behind the admin session and the mutation header like reviews. No schema change: the withdrawal is a `live_reviews` row with applicability `REVOKED`, next to the approvals it withdraws.
- The service's current version stops being approved (`approved_version` cleared, status `REVIEW_REQUIRED`, reason `APPROVAL_REVOKED`). Confidential work to that provider waits again and resumes only after a new review; public work and every other provider are unaffected. Work already admitted may complete, as with any other change.
- Every version of that provider with the same meaning (`claims_digest`) is marked `authorized_by = "REVOKED"`. Carry-forward and the Sandbox's automatic approval skip a meaning whose latest mark is `REVOKED`, so rewording or re-reading the terms can't silently restore what a reviewer withdrew. Approving again works as before, and from then on that approval carries forward normally.

## A real Anthropic receiver · Requested 2026-12-01

- Requested by the product owner in the backend task brief. Providers get `receiver = "local" | "anthropic"` (default `"local"`); `workspaces/production.toml` sets `"anthropic"` on the Anthropic API provider. The Sandbox's fictional providers stay local.
- The decision path does not change. The gateway calls the receiving service only after the engine allows a transfer; for an `"anthropic"` receiver that service sends the document, with a short fixed instruction per processor (code review, contract review, summary), to the Anthropic Messages API over `httpx` (no new dependency). The response is stored in the receipt under the same request ID, so a retried request returns the stored receipt instead of calling the API again, and the gateway still never resends a delivery whose outcome is uncertain.
- `ANTHROPIC_API_KEY` and optional `ANTHROPIC_MODEL` (default `claude-sonnet-5-5`) come from the git-ignored `.env.production`. Only the Anthropic receiver process receives the key, through its environment. The request enables the API's server-side refusal fallback (`fallbacks: "default"`).
- With no key, an HTTP error, a refusal, or no answer within 30 seconds, the local stand-in does the work and the receipt records `handled_by: "LOCAL_FALLBACK"` with the reason. Task views then say "Privora local stand-in (Anthropic unavailable)"; only a stored API response is reported as "Anthropic API" with `left_this_machine: true`. The gateway allows 75 seconds for a remote receiver (30 for local ones) so the fallback has time to run.
- No schema change: who handled the work is part of the stored result.


## Automatic approval in Production, and editable rule versions · Approved 2026-12-01

- Requested by the product owner: Production approves a version automatically when its published terms clearly meet every requirement (`auto_authorize = true`). "Not stated" and unclear wording never qualify, so in practice most real providers still need a reviewer.
- The rule can be changed from the dashboard: `POST /api/rules` creates the next rule version with a required written reason. Versions never change once created; every decision keeps the rule version it was made under. Additive migration `c4e5f6a7b8c9` adds `rule_versions.reason` and `created_by` (`config` or `dashboard`).
- On a rule change (from the dashboard, or a higher version in the registry file at startup) `apply_rule_change` withdraws automatic and carried-forward approvals that no longer meet the rule (reason `RULE_CHANGED`), keeps reviewers' approvals (attestations), approves providers that now meet it when automatic approval is on (unless a reviewer withdrew that meaning), and held work is re-checked. An automatic approval is no longer carried forward to a new version that fails the current rule.
- The registry file supplies the starting rule; dashboard versions are newer and survive restarts; a higher version in the file wins over them.

## Shared hosting suffixes: stopgap list · Pending approval 2026-12-01

- Stopgap for EDGE-21, not an approved design. `SHARED_SUFFIXES` in `privora/live_fetch.py` gains more well-known multi-tenant hosts (gitbook.io, readthedocs.io, gitlab.io, onrender.com, fly.dev, surge.sh, wordpress.com, substack.com, wixsite.com, s3.amazonaws.com, run.app and others), so one tenant's scope no longer covers every other tenant on the same host. `registrable_domain` now uses the longest matching suffix, so three-label suffixes such as `s3.amazonaws.com` work (`bucket.s3.amazonaws.com` is its own site).
- The list stays hand-made and incomplete (for example, region-specific AWS hosts resolve only to the region). A company whose own site is on one of these suffixes (wordpress.com, substack.com) can't be added by its bare domain.
- Proposed replacement, awaiting the product owner's approval because it adds a dependency: the Public Suffix List, private section included.

## Command centre dashboard with 3D views · Approved 2026-12-01

- Requested by the product owner (UI brief, "new UI replaces it", then "push whatever we have"): the dashboard becomes seven routed pages under `/<workspace>/` (Overview, Integrations, Policy Intelligence, Agent Governance, Reviews, Activity & Audit, Settings) and replaces the previous single-page views.
- New frontend dependencies, pinned: `three` 0.187.0, `@react-three/fiber` 9.8.2, `@react-three/drei` 10.7.9, `framer-motion` 12.43.0, `@types/three` 0.187.0 (dev). Frontend only; no backend, schema or security-boundary change.
- Every figure comes from the existing workspace API. The 3D scenes animate only on events from `/api/events` (delivered, held, blocked), never on timers, so the delivery UI stays driven by persisted receipts. Policy explanations are the deterministic readings with their quoted sentences; no model generates text.
- Features the backend lacks (OAuth connectors, named members, notification preferences, per-agent switches) are shown with a Demo tag and save nothing. Without WebGL the scenes fall back to flat views; reduced motion is respected.

## Agents can dry-run a transfer · Approved 2026-12-01

- Approved by the product owner after the online-round feedback on MCP design. New MCP tool `check_transfer(workflow_id, resource_id)`: the same registration checks as `submit_task`, then the worker's own `evaluate()` on the current terms, approvals and rule. Returns `WOULD_SEND`, `WOULD_WAIT` or `WOULD_BLOCK` with the trace, policy version and rule version. Read-only: no task, no event, no transfer. It is advisory; `submit_task` still decides when the task is processed.
- Every MCP tool now has a title and annotations (`readOnlyHint`, `idempotentHint`, `openWorldHint`, and for `submit_task` `destructiveHint: false`). Refusals name the next step for the agent. No change to who may call what.
- Considered and not approved for now: an agent-side `cancel_task`, a waiting `get_task_status`, and hiding `get_workload_session` in Production.
- The dashboard that carried these actions at the time was later replaced by the task-led product UI (below), which has the same actions.
## Dashboard rebuilt as a plain, task-led product UI · Approved 2026-12-01

- Requested by the product owner after reviewing the command-centre UI ("absolutely re-do this", "construct it from bare bones, straight from the back end"): the 3D views are removed and the dashboard is rebuilt around the questions an administrator and a judge actually ask. Supersedes "Command centre dashboard with 3D views".
- Five routed pages under `/<workspace>/`: Home (status, what needs attention, live traffic, per-minute chart, services, latest requests; in the Sandbox a guided test), Policy changes (list and per-change evidence with actions), Services (list, add, per-service readings, approval, versions), Requests (filterable, paged, exportable list and per-request trace, timeline and receipt) and Rules & setup (rule editor, history, agents, workspace settings). Detail pages have their own URLs.
- Dependencies removed: `three`, `@react-three/fiber`, `@react-three/drei`, `framer-motion`, `@types/three`. No dependency added. Visuals are SVG and CSS: the live traffic map and chart draw only persisted decisions from `/api/events` and `/api/activity`; nothing is generated by the browser. All motion is off under `prefers-reduced-motion`.
- The Demo-tagged placeholder features (OAuth connectors, named members, notification preferences, per-agent switches) are removed rather than shown, since they saved nothing.
- Additive backend changes, no change to decisions, schema or security boundaries: `GET /api/tasks` gains `classification`, `change`, `offset` and an `X-Total-Count` header; `GET /api/changes/{id}` gains `held_groups`; `GET /api/overview` gains `sources` (document sources with watched terms); new `GET /api/activity` (decisions per minute plus the changes observed in the window) and `POST /api/changes/{id}/cancel-held` (cancels each held task through the existing single-task cancel).

## wHACKiest commit classification and README Action (Brownie Challenge 1) · Approved 2026-12-01

- Requested by the team for wHACKiest Brownie Challenge 1. Developer tooling only, in `tools/whackiest/`; it does not touch Privora's gateway, engine, database or security boundaries.
- Git hooks (`pre-commit`, `prepare-commit-msg`, `commit-msg`) classify staged changes into the wHACKiest prefixes and suggest a message to review in the editor; `commit-msg` enforces `<prefix>: <description>`. Hooks are installed per clone (`whackiest.py install`), never forced on teammates; an existing hook is kept and still runs first.
- A composite GitHub Action (`tools/whackiest/action.yml`) and `.github/workflows/whackiest-readme.yml` keep a generated, marked section of `README.md` specific to the project type, and propose changes as a pull request. Text outside the markers is never changed.
- No new runtime dependency: the tool is standard-library Python 3.8+. With an `ANTHROPIC_API_KEY` secret and the `anthropic` package (installed only inside the Action), Claude (`claude-opus-5-5`, structured JSON output, server-side refusal fallback) writes messages and sections; its output is validated and deterministic rules are the fallback. This is the only place an LLM is used, and it never takes part in authorization.

## Blast radius of a policy change · Approved 2026-12-01

- Requested by the product owner for the offline evaluation. New read-only admin endpoint `GET /api/services/{id}/blast-radius` (optional `?version=`): what the service received per terms version (deliveries, confidential deliveries, documents with bytes from receipts, first and last sent, agents and departments), what is held now, and which documents are registered to go there next. No schema change: every task already records `policy_version`, and receipts record byte counts.
- The task-led dashboard shows it on each service page (exposure before anything changes) and on each policy-change page, scoped to the previous version (what left under terms that no longer apply). A map draws the service, the documents that reached it and the agents who sent them; an exposure list downloads as CSV in the browser. It reports and never recalls anything: delivered data can't be taken back.
- Approved by the product owner on GitHub, together with Sarthak's two pull requests (#2 dashboard, #3 Brownie tooling). The Brownie hooks also got a Windows fix: the installed hooks use the interpreter that installed them, then a real `python3`/`python`, then `py`, and an existing hook is renamed only after it is closed.

## Dashboard: the blast-radius UI with Astitva's redesign · Approved 2026-12-01

- Decided by the product owner: the dashboard on `master` is the earlier single-page UI that carries the blast radius map (branch `naitik/blast-radius`), merged with Astitva's redesign of that same UI (branch `astitva/dashboard-ui`; both branch from `4b14ecb`, so this was a git merge with three conflicts). It replaces the task-led UI from Sarthak's PR #2, which stays in history; the backend features that PR added (`/api/activity`, task paging and filters, held work grouped by document) remain available in the API.
- From Astitva: paper (light) and obsidian (dark) themes with a toggle applied before first paint, glass rail and top bar, a Ctrl/⌘K command menu, typewriter titles, a calm-motion setting, and the rebuilt gate scene and live request board on the overview. Every animation of traffic is driven by `/api/events`, as he designed it.
- Kept from the blast-radius UI: the blast radius panel and map on service and policy-change pages, red/green clause diffs, collapsed version history (now with his draw-in animation), and the withdraw, rule editing, audit export and cancel actions.
- Theme and motion choices are per-browser conveniences kept in local storage. Frontend only, no new dependencies, no backend change.

## Privacy Autopilot, phase 1: a sanitisation preview · Approved 2026-12-01

- Approved by the product owner. New module `privora/sanitize.py`: deterministic detection (patterns and context, no language model) of credentials, financial, personal, business-confidential and infrastructure data; per-category rules (allow, redact, tokenise, mask, review, block) adjusted by destination and agent; and a decision of ALLOW, SANITISE, REVIEW or BLOCK. Names and addresses are low-confidence guesses that a person confirms or dismisses; a review never lifts a block. Secrets and infrastructure details are never partially masked.
- New read-only admin endpoints: `GET /api/sanitize/config`, `POST /api/sanitize/preview` (admin session and the mutation header; text up to 20,000 characters, used for that request only, never logged or stored) and `GET /api/sanitize/sessions` (metadata only: counts, categories, actions and the decision, kept in memory, at most 200, cleared on restart). No schema change.
- The dashboard gains a Privacy Autopilot page (sidebar, under Policy changes) in the existing design: figure cards from these sessions, payload editor with three fictional samples, highlighted findings, a pipeline animation that plays the returned decision, before/after comparison with copy and a report that never includes the original text, rules, and history. It is labelled a preview: it does not change what happens to agent traffic.
- Text files (.txt, .csv, .json, .md, .eml, logs, source code; up to 200,000 characters) can be dropped in: the browser reads them and sends only the text for that request. The session history records that a file was used and its extension, never its name. PDF and Word would need new libraries and are not supported.
- Phase 2, not yet approved: run the same engine in the delivery path, between reading a document and delivering it, with a per-workflow policy, and record what was removed (categories and counts, never values) in the receipt. That changes a security boundary and needs its own decision.


## Outgoing email, spoken alerts and exports · Built from the backlog 2026-12-01 (I5, I6, I10)

- Built by the Integrations B lane from `docs/AGENT_BACKLOG.md` (I5, I6, I10 carry no approval mark). New package `privora/integrations/`, mounted by one `register(...)` call at the end of `create_app`. No schema change, no new dependency (SMTP is `smtplib`; ElevenLabs and OTLP are plain `httpx` calls), no change to decisions.
- Every integration is off until its setting is in the workspace env file. They read the instance's own read models (the dashboard endpoints' functions, called in-process) and the database; none of them can approve, release or change anything. Messages are built from names, counts, versions, readings' labels, quotes from providers' published terms and dashboard links; document contents and receivers' results are never read (tests plant canary strings in documents and check every email, spoken sentence, log and export).
- Email: review requests link to the change page, where approving still needs sign-in and evidence; daily digest and weekly summary (with the dashboard's audit CSV) on a schedule; blast-radius notices list documents and counts per person. `smtp://` to another machine must offer STARTTLS.
- Spoken alerts: one deterministic sentence per policy change (read from the database, so it works without the event hub) or hub event; audio from ElevenLabs is cached on disk per sentence and each alert's sentence is fixed when first built, so nothing is paid for twice. The dashboard player is off until a viewer switches it on, can be muted, and shows the sentence as text.
- Exports: an evidence-pack zip (rules, approvals with evidence, policy versions with digests and readings, changes, audit CSV, verification notes, manifest with SHA-256, index), and decision logs that follow the persisted task events to a JSON-lines file (resumes after a restart) and/or an OTLP/HTTP collector (retries without loss).
- Joins the event hub (I1, Integrations A lane) through `privora/integrations/_events.py`, which falls back to a local registry until `privora/events.py` is merged.

## "Ask Privora" read-only voice agent tools · Proposed, awaiting approval (I7)

- What it changes: a new access path. With `LIVE_VOICE_AGENT_TOKEN` set (24+ characters, unique), `POST /api/voice-agent/tools/{status,held_work,last_change,why_held,blast_radius,request_action}` answers an ElevenLabs agent's webhook tools. Without the setting the routes answer 404, so behaviour is unchanged by default.
- Boundary: the token is accepted only on these routes (the dashboard API and MCP refuse it); every tool only reads; there is no tool that approves, cancels, withdraws or changes the rule, and `request_action` or any other name returns a refusal pointing to the dashboard. Answers carry a deterministic `say` sentence. Rate-limited to 120 calls a minute.
- To run it for real the tools path must be reachable from ElevenLabs over HTTPS (a tunnel limited to that path). That exposure is the part that needs the product owner's decision. When I2 (scoped automation tokens) is approved, a `read`-scoped token should replace the dedicated setting.
- `integrations/voice-agent/` has the agent and tool configuration; it has not been created or run in ElevenLabs.

## Slack chat-ops · Proposed, awaiting approval (I9)

- What it changes: approval-related actions from outside the dashboard. With `LIVE_SLACK_WEBHOOK` set, a policy change that withdraws approval is posted as a Block Kit message with "Open in Privora", "Keep held" and "Request approval". With `LIVE_SLACK_SIGNING_SECRET` set, `POST /api/integrations/slack/actions` accepts button callbacks whose Slack signature verifies (HMAC-SHA256, at most five minutes old). Without the settings nothing is posted and the callback route answers 404.
- Boundary: no button approves. "Keep held" changes nothing; "Request approval" emails the reviewers (when email is set up) and replies with the change page's link, where a person signs in and writes evidence. Replies go only to `https://hooks.slack.com/` response URLs. Every click (Slack user ID and name, change, action, `approved: false`) is appended to `logs/<workspace>-chatops.jsonl` and shown at `GET /api/integrations/slack`; putting those clicks in the database audit would be a schema change, not made here.
- Not run against a real Slack workspace: no Slack app or workspace was available. Tests cover the message, signature checks (unsigned, wrong secret, stale, tampered), replays, malformed payloads and that state is unchanged after every click.
