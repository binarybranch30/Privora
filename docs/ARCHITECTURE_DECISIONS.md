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

## Shared hosting suffixes: stopgap list · Superseded 2026-12-02 by the Public Suffix List (E1)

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


## Per-judge isolation on the Policy Sandbox site (backlog D3) · Approved 2026-12-02

- Problem: the brief (section 11) asks that simultaneous judges don't interfere. Today everyone shares one passcode and one set of terms, and an editor opened before someone else's publish silently overwrites it on save.
- Option A (built, off by default): short-lived judge sessions. Each sign-in gets a generated code such as `J-7KQ2` (no I, O, 0 or 1) and an optional display name; each revision records the code. The editor submits the revision it started from, and a publish or revert based on an older revision is refused with HTTP 409, showing who published in between and keeping the judge's text to try again (checked under the database's write lock, so two judges can't both pass). The published page adds one line inside `<main>`, "Published by judge session J-7KQ2.", which is the text Privora reads: the version Privora stores, and the before/after passage on the dashboard's policy-change page, name the session whose edit caused the change. Only the generated code goes there, never the judge's own name, so it can't add a claim; a test checks the line yields no claim. `GET /api/status` and `GET /api/revisions/{slug}` expose the same codes as JSON for a future dashboard badge.
- Option B (not built): one editor at a time with a visible lock. Simpler to explain, but a judge who walks away holds the lock until it times out, and it stops judges from trying edits in parallel, which is the point of the demo.
- Recommendation: A. Judges keep editing at once; nothing is overwritten silently; Privora still learns about a change only by fetching the public page, so no new channel between the site and Privora.
- Switch: `POLICY_SITE_JUDGE_SESSIONS=1` on the policy site (`POLICY_SITE_JUDGE_SESSION_HOURS`, default 2). Off, the site behaves as before: no codes, no `base` check, 12-hour sign-ins. Privora, its engine, schema and approvals are unchanged either way; the extra line only changes the text of new versions, and a version whose meaning matches an approved one carries that approval forward as today.
- Not done: a structured "edited by" badge on the dashboard (Frontend lane; it would read the site's `/api/status`, which Privora deliberately never calls today, so that needs its own decision).

## Four more policy dimensions (F2) · Approved 2026-12-02

- Backlog item F2 (brief, section 12). `privora/claims.py` reads four more topics with the same rule as the original four: a quoted sentence or "unclear", never a guess. **Residency** (the places named: `EU`, `UK`, `CH`, `EUROPE`, `US`, `CA`, `AU`, `IN`, `JP`, `SG`, `BR`, `KR`, `CUSTOMER_SELECTED` for "the region you select", `GLOBAL` for "any country"; every place named counts, and `GLOBAL` covers them all). **Secondary use** of customer content beyond providing the service, training excluded (`NONE`, `WITH_CONSENT`, `AGGREGATED`, `PERMITTED`, `ADVERTISING`; worst case wins). **Deletion on request** (`VERIFIED` when the provider confirms or certifies it, `UNVERIFIED`, `NOT_COMMITTED`; commitments add up, an explicit refusal wins; deletion at the end of a retention period stays a retention reading). **Opt-out scope** (`ACCOUNT` for organisation- or workspace-wide, `PER_USER` for per user, chat or device, `NONE` when no opt-out is offered; an opt-out with no stated reach is unclear).
- Off by default, in two places. A workspace must set `extended_dimensions = true` in its registry file before a rule version may set requirements on these topics (otherwise the registry and `POST /api/rules` refuse it); and a topic is enforced only when the current rule version lists accepted values for it (`residency`, `secondary_use`, `deletion`, `opt_out` in `[rule.confidential]`). Rule versions without them are stored exactly as before, so `sync_registry`'s "a published version cannot change" check is unaffected.
- The meaning fingerprint (`claims_digest`) covers the four original topics plus only the extended topics the current rule enforces. Without extended requirements every fingerprint is exactly what it was, so carry-forward, relevance ("wording only") and automatic approval behave as now. When a rule adds or drops one, the next version's fingerprint differs from the last approved one, so an approval is re-earned rather than carried (conservative). A reviewer's withdrawal sticks across that change: `meaning_revoked` matches the stored fingerprint of these readings under every choice of extended topics.
- Versions read before these topics existed have no extended readings. When a rule starts enforcing one, `apply_rule_change` reads the extended topics of each current version from its stored text and adds them (core readings and the stored fingerprint are left untouched). Change records list an extended topic only when it is enforced.
- Readings are shown, never enforced, while off: provider views gain `extended_dimensions` (with `enforced` and `check`) and service detail `extended_claims`; `dimensions` and `claims` keep the four original topics. No schema change: readings are ordinary `policy_claims` rows.
- The four Sandbox baselines read every new topic without an unclear sentence (`python -m workspaces.sandbox.check_baselines`: `ambiguous: 0`); the check script now finds the baselines relative to the repository instead of a fixed Windows path.
- Needs the product owner's decision: whether to enable it, and in which workspace's rule.

## Held work moves to a pre-approved alternative (F1) · Approved 2026-12-02

- Backlog item F1 (brief, stage 6, "keep authorized work moving"). Changes the security model's "nothing fails over to another provider" when switched on, so it is off by default: `[workspace] reroute = false`. With it off, `alternatives` in the registry are accepted but never used, and held work only waits, exactly as now.
- A workflow may list `alternatives = ["provider-id", ...]` (at most five, in order of preference). The registry refuses an unknown provider, the workflow's own provider, a duplicate, or a provider that doesn't offer the workflow's processor. Listing a provider there, in the trusted registry file, is the approval; nothing from an MCP client or a model can name a destination.
- When a confidential task is held (`WAITING_POLICY`), at the hold and at every re-check, the queue evaluates the workflow's own provider and then each alternative, in order, with the same `evaluate()` as any transfer (registered and enabled destination, fresh terms within the grace period, approved current version, every requirement). The first that is allowed now takes the task. An unlisted, unapproved, stale or disabled provider never qualifies; a public task is never moved.
- The move rewrites the one task row in the same transaction as the re-check: `provider_id` becomes the alternative, the task is `QUEUED` again with reason `REROUTED`, and a `REROUTED` event records both providers, the reason the first was held, the change that held it and the alternative's full decision trace. A restart can't repeat or duplicate it, and the agent's retry with the same `client_task_id` returns the same task. The worker then decides again for the alternative before reading the document, so a provider that changed in between holds it again.
- Only waiting work with no receipt moves. Work that reached a receiver, and `INTERRUPTED` work whose delivery outcome is uncertain, never moves. A task moves at most three times. The receipt is written by the receiver that actually got the work, and every task view's `delivery.provider` and new `rerouted_from` say which.
- Dashboard data (additive): `GET /api/changes/{id}` gains `rerouted` (tasks this change held that moved, with `from`, `to`, `held_reason`); `GET /api/services/{id}/blast-radius` gains `rerouted` (`away`, `in` by status, and the configured `alternatives`); the MCP `check_transfer` result gains `would_reroute_to`. No schema change.
- Not done here: the Sandbox example (CodePilot → a second code-review service) needs the Sandbox lane's new services (S1); with them, add `alternatives` to the code-review workflows in `workspaces/sandbox.toml` and `reroute = true`.
- Needs the product owner's decision: whether to enable it, and for which workflows.

## Claude-suggested readings of unclear wording (C1) · Approved 2026-12-02

- Backlog item C1 (brief, 3.2: LLM-assisted extraction validated against the source text). New module `privora/reading_assist.py`. When the current version of a provider's terms has a topic the deterministic reader marks unclear, an administrator can ask Claude (`claude-opus-5-5`, structured JSON output, server-side refusal fallback `fallbacks: "default"`, effort `medium`) for a suggested reading of each unclear topic with the exact sentence it relies on.
- A suggestion is kept only if its topic was unclear, its reading is one of the topic's known values, and its quote appears word for word in the stored policy text (only line breaks and repeated spaces are ignored). Everything else is discarded and counted. The provider's terms are sent as delimited, untrusted data; the instructions tell the model not to follow anything inside them.
- Suggestions never change anything. They are held in memory per service and version (at most 200, cleared on restart), shown with the label "Suggested by Claude (a language model). Not used for any decision…", and not read by the claims reader, policy state, engine, registry or task queue (a test checks none of them imports the module). The topic stays unclear and held work stays held until the terms change or a reviewer approves with evidence, exactly as now.
- Off unless all three hold: `[workspace] reading_suggestions = true`, `ANTHROPIC_API_KEY` in the workspace env file (already read for the Anthropic receiver; never logged or returned), and the `anthropic` package installed. The package is **not added**: it is a new dependency awaiting approval (`uv add --optional assist "anthropic>=1,<2"`). Until then the endpoints answer that the package isn't installed. Tests use a mocked client; no real API call was made.
- New endpoints, admin session: `GET /api/services/{id}/suggestions` (what is stored for the current version and whether the feature is available) and `POST /api/services/{id}/suggestions` (also the mutation header; one API call per version, then cached; `409` when nothing is unclear, `503` when the feature is off). Only the provider's public terms leave the machine, which the Phase 2 decision already allows ("LLM assistance receives public policy excerpts and cannot decide transfers").
- Needs: the product owner's approval of the feature and of the `anthropic` dependency, and a real key to try it against live terms.

## Public Suffix List instead of the stopgap (E1) · Approved 2026-12-02

- Backlog item E1; replaces the "Shared hosting suffixes: stopgap list" record above once approved. Chosen form: a **vendored, pinned copy** of the Public Suffix List, not a new package. `privora/data/public_suffix_list.dat` (version `2026-11-30_18-44-25_UTC`, upstream commit `38e0f384d199f2c98b7417f699adfbe1df144e49`, 346 KB, MPL-2.0 like the upstream file) and `privora/data/public_suffix_list.json` (source, version, commit, SHA-256). `privora/public_suffix.py` parses it (normal, wildcard and exception rules, ICANN and PRIVATE sections, internationalised names) and refuses a copy whose digest doesn't match the manifest. `scripts/update_public_suffix_list.py` downloads from the one URL the list's maintainers support, refuses anything that doesn't parse or drops a suffix Privora relies on, prints what changed and rewrites both files; `--check` verifies the copy.
- Off by default: `PRIVORA_PUBLIC_SUFFIX_LIST=1` in the instance's environment switches `registrable_domain` and `SiteScope` from the hand-made `SHARED_SUFFIXES` to the list. With it on, a host that is itself a PRIVATE-section suffix (`github.io`, `www.wordpress.com`) is a hosting company's own site, scoped to that exact host; an ICANN suffix (`co.uk`) belongs to nobody; anything else is its public suffix plus one label (`acme.gitbook.io`, `bucket.s3.amazonaws.com`).
- Eleven multi-tenant hosts from the stopgap are not in the list as of this copy (`amazonaws.com`, `atlassian.net`, `glitch.me`, `neocities.org`, `run.app`, `sharepoint.com`, `squarespace.com`, `statuspage.io`, `substack.com`, `tumblr.com`, `wordpress.com`); they stay as `EXTRA_SHARED_SUFFIXES` so no EDGE-21 case regresses. The list adds thousands the stopgap missed (for example `lovable.app`, `framer.app`, `readthedocs-hosted.com`).
- The whole test suite passes with the switch off and on, including every EDGE-21 test. Needs the product owner's decision to switch it on (and then to remove the stopgap list).

## Event hub: typed, signed outgoing events · Approved 2026-12-02

- Backlog I1, built on branch `claude/swarm-integrations-a-5c55be` behind `LIVE_EVENT_HUB=on` (off by default; with it off nothing changes, including `LIVE_ALERT_WEBHOOK`). New outbound data flow, so it needs the product owner's approval before it is switched on anywhere.
- `privora/events.py` publishes twelve event types (`policy.changed`, `policy.unreadable`, `work.held`, `work.released`, `work.blocked`, `review.needed`, `review.approved`, `approval.withdrawn`, `rule.changed`, `autopilot.blocked`, `notice.received`, `test`) to in-process subscribers and to the webhooks in `LIVE_WEBHOOKS`. Each POST is signed (`X-Privora-Signature: sha256=` HMAC of the body), carries the event id, is tried up to 3 times with backoff and recorded in a delivery log (new table `integration_deliveries`: event, target, status, attempts, HTTP status, error; never the body or the URL).
- Events are reports built after the decision's transaction commits: the policy events from `refresh`, review, revoke and rule-change handlers in `app.py`; `work.held` from the existing alert hook (`HoldAlerts` gains a `publish` option); `work.released` and `work.blocked` by reading persisted `task_events` every 2 seconds, so the queue needs no new hook. Publishing never blocks or raises; deliveries run as separate tasks with a 5-second timeout; a full queue drops events rather than wait. Tests show a hanging webhook leaves decisions unaffected.
- Data carries ids, names, counts, policy quotes and dashboard links, never document contents; keys that could carry document text are stripped and sizes capped. Webhook URLs and secrets are never returned by the API or logged.
- `LIVE_ALERT_WEBHOOK` stays: with the hub on it is an unsigned `work.held` subscriber that receives the original message, now retried and logged.

## Scoped automation tokens · Approved 2026-12-02

- Backlog I2, behind `LIVE_AUTOMATION_TOKENS=on` (off by default: bearer tokens are then refused on the dashboard API as before). An authentication change, so it needs approval.
- An administrator creates a token with a name and scopes; it is shown once and stored as a SHA-256 hash (table `automation_tokens`); revoking it takes effect on the next request. Every use and every refusal of a known token is recorded with the token's name (table `automation_token_uses`, `GET /api/tokens/uses`).
- Scopes: `read` (dashboard GETs), `refresh` (read a provider's terms now; submit a vendor notice), `review:request` (publish `review.needed`; changes nothing), `tasks:cancel` (cancel queued or held tasks; reason `CANCELLED_BY_AUTOMATION`, the only change to `tasks.py` is that `cancel` takes a reason). No scope can approve terms, withdraw an approval, change the rule, add or remove providers, start the workload, run Privacy Autopilot previews, read integration settings or manage tokens: those stay with a signed-in person. Tokens never work on `/mcp/`, which keeps its per-actor credentials.

## Vendor-notice inbox · Approved 2026-12-02

- Backlog I4, behind `LIVE_NOTICES=on` (off by default: `/api/notices*` answers 404). A new untrusted input, so it needs approval.
- `POST /api/notices` (an admin, or a token with `refresh`) and an optional IMAP poller (`LIVE_NOTICE_IMAP`, IMAPS only, also off by default) record a provider's "we're changing our terms" email (table `vendor_notices`). Matching uses the sender's registrable domain, or `LIVE_NOTICE_SENDERS` for providers whose terms page is elsewhere; a domain shared by several providers needs the email to name exactly one.
- Deterministic extraction only: an effective date counts only in a sentence that says the terms take effect; links are classified without fetching. No language model is involved.
- What a notice can cause: (a) an immediate re-read of the provider's configured page through the normal monitor, at most once per 30 seconds per provider; (b) one preview read of a linked page that looks like terms, through the hardened fetcher and limited to the provider's own registrable domain (off-domain redirects refused, and checked again), evaluated against the current rule and stored only on the notice; (c) the "upcoming change" read model (`GET /api/notices/upcoming`); (d) `notice.received`. A link on any other domain is never fetched. A notice never creates a version or a claim, never changes an approval, a task or a decision. The sender address can be forged; the worst a forged notice causes is a re-read of a watched page and one preview read on that provider's own domain.

## n8n workflow pack · For information

- Backlog I3: `integrations/n8n/` holds seven importable workflows, their READMEs, the generator and `verify_receiver.py`. They use only the APIs above (webhooks, read and refresh tokens) and an actor token on the ordinary MCP endpoint; nothing in Privora changes for them. They were validated as JSON and their Code nodes were run in Node.js against real events; they were not run in a real n8n.

## Outgoing email, spoken alerts and exports · Built from the backlog 2026-12-01 (I5, I6, I10)

- Built by the Integrations B lane from `docs/AGENT_BACKLOG.md` (I5, I6, I10 carry no approval mark). New package `privora/integrations/`, mounted by one `register(...)` call at the end of `create_app`. No schema change, no new dependency (SMTP is `smtplib`; ElevenLabs and OTLP are plain `httpx` calls), no change to decisions.
- Every integration is off until its setting is in the workspace env file. They read the instance's own read models (the dashboard endpoints' functions, called in-process) and the database; none of them can approve, release or change anything. Messages are built from names, counts, versions, readings' labels, quotes from providers' published terms and dashboard links; document contents and receivers' results are never read (tests plant canary strings in documents and check every email, spoken sentence, log and export).
- Email: review requests link to the change page, where approving still needs sign-in and evidence; daily digest and weekly summary (with the dashboard's audit CSV) on a schedule; blast-radius notices list documents and counts per person. `smtp://` to another machine must offer STARTTLS.
- Spoken alerts: one deterministic sentence per policy change (read from the database, so it works without the event hub) or hub event; audio from ElevenLabs is cached on disk per sentence and each alert's sentence is fixed when first built, so nothing is paid for twice. The dashboard player is off until a viewer switches it on, can be muted, and shows the sentence as text.
- Exports: an evidence-pack zip (rules, approvals with evidence, policy versions with digests and readings, changes, audit CSV, verification notes, manifest with SHA-256, index), and decision logs that follow the persisted task events to a JSON-lines file (resumes after a restart) and/or an OTLP/HTTP collector (retries without loss).
- Joins the event hub (I1, Integrations A lane) through `privora/integrations/_events.py`, which falls back to a local registry until `privora/events.py` is merged.

## "Ask Privora" read-only voice agent tools · Approved 2026-12-02 (I7)

- What it changes: a new access path. With `LIVE_VOICE_AGENT_TOKEN` set (24+ characters, unique), `POST /api/voice-agent/tools/{status,held_work,last_change,why_held,blast_radius,request_action}` answers an ElevenLabs agent's webhook tools. Without the setting the routes answer 404, so behaviour is unchanged by default.
- Boundary: the token is accepted only on these routes (the dashboard API and MCP refuse it); every tool only reads; there is no tool that approves, cancels, withdraws or changes the rule, and `request_action` or any other name returns a refusal pointing to the dashboard. Answers carry a deterministic `say` sentence. Rate-limited to 120 calls a minute.
- To run it for real the tools path must be reachable from ElevenLabs over HTTPS (a tunnel limited to that path). That exposure is the part that needs the product owner's decision. When I2 (scoped automation tokens) is approved, a `read`-scoped token should replace the dedicated setting.
- `integrations/voice-agent/` has the agent and tool configuration; it has not been created or run in ElevenLabs.

## Slack chat-ops · Approved 2026-12-02 (I9)

- What it changes: approval-related actions from outside the dashboard. With `LIVE_SLACK_WEBHOOK` set, a policy change that withdraws approval is posted as a Block Kit message with "Open in Privora", "Keep held" and "Request approval". With `LIVE_SLACK_SIGNING_SECRET` set, `POST /api/integrations/slack/actions` accepts button callbacks whose Slack signature verifies (HMAC-SHA256, at most five minutes old). Without the settings nothing is posted and the callback route answers 404.
- Boundary: no button approves. "Keep held" changes nothing; "Request approval" emails the reviewers (when email is set up) and replies with the change page's link, where a person signs in and writes evidence. Replies go only to `https://hooks.slack.com/` response URLs. Every click (Slack user ID and name, change, action, `approved: false`) is appended to `logs/<workspace>-chatops.jsonl` and shown at `GET /api/integrations/slack`; putting those clicks in the database audit would be a schema change, not made here.
- Not run against a real Slack workspace: no Slack app or workspace was available. Tests cover the message, signature checks (unsigned, wrong secret, stale, tampered), replays, malformed payloads and that state is unchanged after every click.

## End-to-end dashboard tests with Playwright · Approved 2026-12-02

- Backlog D4. Adds `@playwright/test` (pinned, 1.60.0) as a **dev dependency only** of `frontend/`; nothing in the shipped dashboard or the backend imports it. `npm --prefix frontend run e2e` runs the suite.
- The suite starts its own stack and never the live one: a Privora instance for a workspace named `e2e` (port 3131) with its own PostgreSQL database and role `privora_e2e` (dropped and recreated each run through `E2E_PG_ADMIN_URL`, then dropped again), the Policy Sandbox site with its own certificate, SQLite file and random passcode (3132), the Northstar workload, and a production build of the dashboard in `frontend/.next-e2e` (3130). It writes nothing to `.env.*` or `secrets/`; the registry is a copy of `workspaces/sandbox.toml` with the workspace ID and policy-site port changed, in a temporary folder.
- `next.config.ts` reads `PRIVORA_NEXT_DIST_DIR` (only values like `.next-e2e`) so the suite's build never overwrites the normal one. Unset, nothing changes.
- `.github/workflows/e2e.yml` runs only on `workflow_dispatch` until this is approved; after approval add `pull_request`. Screenshots, traces and the stack's logs are uploaded when it fails.
- Undo: remove the dev dependency, `frontend/e2e/`, `frontend/playwright.config.ts`, the workflow and the `distDir` line.

## Monitor health read endpoint · Approved 2026-12-02

- Backlog O2. `GET /api/monitor` (admin session, read-only, additive) reports per watched terms page: last successful read, last attempt, fetch status, a state (`OK`, `PENDING`, `FAILING`, `EXPIRED`, `UNREADABLE`, `LATE`) and the seconds of grace left, computed on the server from `check_seconds` and `stale_seconds`. It changes no decision and no stored data; the engine's own freshness check (`tasks.fresh`) is unchanged. `LATE` means no read attempt for three check intervals plus 30 s, which suggests the monitor itself stopped.
- The dashboard shows a Monitor health page and a banner on the overview while any watched page is failing, late or past its grace period.

## Launcher: no-Docker database, movable ports, LAN fallback for the policy site · Approved 2026-12-02

- Backlog items D1 and O1 (Ops lane, branch `claude/swarm-ops-docs-1ce5b2`). Nothing changes unless an option is used; the defaults are the same ports and the same Docker database.
- `--no-docker` / `-NoDocker`: `scripts/provision_workspace.py --admin-url` (or `PRIVORA_DATABASE_ADMIN_URL`) creates each workspace's role and database over a direct psycopg connection as a role that may create roles and databases, instead of `docker exec … psql`. The isolation model is unchanged: one database and role `privora_<workspace>` per workspace, `REVOKE CONNECT … FROM PUBLIC`. The admin URL is used only by provisioning and is never written to `.env.<workspace>`.
- `PRIVORA_*_PORT` moves the four local ports. A moved Policy Sandbox port writes a generated copy of the Sandbox registry (`secrets/sandbox.local.toml`, git-ignored) in which only `fixture = true` loopback addresses change. The trusted registry file itself is not edited.
- `PRIVORA_POLICY_SITE_LAN=1` (demo fallback, off by default) binds the **local Policy Sandbox site** to all interfaces so judges on the same hotspot can edit it. The site holds only fictional terms and stays behind its passcode, as the public Render copy already is. Privora's instances, MCP endpoints and dashboard stay on loopback, and Privora still reads the site over 127.0.0.1 with its own certificate. Why approval: it opens a listening port on the venue network.
- `.github/workflows/keep-policy-site-awake.yml` pings the public site's `/robots.txt` every 10 minutes when the repository variable `POLICY_SITE_URL` is set. It has no permissions (`permissions: {}`) and uses no secrets.
- The stop logic in `start.sh` / `scripts/start.ps1` now stops only processes belonging to its own checkout. Before, it could stop a different copy's Privora, including the live demo.

## Merging the swarm integration branch (PR #5) · Approved 2026-12-02

- Naitik (product owner) approved merging PR #5 into `master`; Sarthak relayed the approval on 2026-12-02.
- This covers the database migration `d8e9f0a1b2c3_integrations`, the Playwright dev dependency and the vendored Public Suffix List landing on `master`.
- Every feature above marked "Proposed, awaiting approval" is merged but **stays switched off**. Each one still needs its own go-ahead before its setting is turned on in a workspace. Merging doesn't turn any of them on.

## The thirteen proposed features · Approved 2026-12-02

- Naitik (product owner) approved all thirteen features merged in PR #5; Sarthak relayed the decision on 2026-12-02. Each entry above now reads "Approved 2026-12-02". The stopgap suffix list is superseded by E1, but stays in the code as the `PRIVORA_PUBLIC_SUFFIX_LIST=0` fallback until it's removed.
- How each one is switched on:
  - **Per-judge sessions (D3):** on by default on the policy site. `POLICY_SITE_JUDGE_SESSIONS=0` turns it off.
  - **Public Suffix List (E1):** on by default. `PRIVORA_PUBLIC_SUFFIX_LIST=0` goes back to the stopgap list.
  - **Extended dimensions (F2), rerouting (F1) and reading suggestions (C1):** `extended_dimensions`, `reroute` and `reading_suggestions` are set to `true` in both `workspaces/sandbox.toml` and `workspaces/production.toml`.
  - **Event hub, automation tokens and vendor notices:** `scripts/provision_workspace.py`, run by every start, writes `LIVE_EVENT_HUB=on`, `LIVE_AUTOMATION_TOKENS=on` and `LIVE_NOTICES=on` into `.env.<workspace>` unless the file already sets them. A line set to `off` is kept.
  - **"Ask Privora" voice tools (I7):** provisioning generates `LIVE_VOICE_AGENT_TOKEN` once per workspace.
  - **Playwright e2e tests:** `.github/workflows/e2e.yml` now also runs on `pull_request`.
  - **Monitor health and the launcher options:** these had no switch; the approval accepts them as they are.
- Dependency: `anthropic>=1,<2` is added as a regular dependency, not the optional `assist` extra proposed in C1, so the launchers' plain `uv sync --locked` installs it.
- Features that are on but still need an account or a key, and do nothing until they get one:
  - **C1:** `ANTHROPIC_API_KEY`.
  - **Slack (I9):** `LIVE_SLACK_WEBHOOK`, plus `LIVE_SLACK_SIGNING_SECRET` for the buttons.
  - **Voice agent (I7):** an ElevenLabs agent set up with the generated token.
  - **Vendor notices by mail:** `LIVE_NOTICE_IMAP` (posting a notice through the API works without it).
  - **Rerouting (F1):** a workflow that lists `alternatives`. No Sandbox workflow does yet, because every Sandbox provider offers a different processor.
  - **Extended dimensions (F2):** only enforced once a rule version lists accepted values for them. Neither workspace's rule does yet.

## Keeping work moving when terms change at a bad time · Approved 2026-12-02

- **Why:** a change overnight held work until it expired (`task_ttl_minutes`) before anyone was awake, and held work had no limit other than expiry.
- **Business hours** (`privora/continuity.py`). Set `business_hours` ("09:00-18:00"), `business_days` and `timezone` in `[workspace]`.
  - A task whose expiry passes outside those hours is kept until the next opening plus `morning_grace_minutes` (event `HOLD_EXTENDED`).
  - At each opening, `work.briefing` summarises what is waiting. It goes to email, Slack and spoken alerts.
  - With `business_hours` unset, nothing changes.
- **Hold limit per workflow:** `max_hold_minutes`, with `when_held_too_long` set to one of:
  - `escalate`: keep waiting, record `OVERDUE` once, publish `work.overdue`.
  - `cancel`: `CANCELLED` with reason `HOLD_LIMIT_REACHED`, so the agent sees why; publishes `work.stopped`.
  - `redact`: send a redacted copy to the same provider, described below.
  - Without `max_hold_minutes`, nothing changes.
- **Redacted copy, the only option that sends anything.** It needs `workspace.redacted_fallback = true`, and the registry refuses `redact` without it. This is a security-boundary change: part of a confidential document leaves for a provider whose terms fail the confidential rule.
  - The engine decides the copy as public data, so the rule must allow public transfers and the provider must be registered and enabled.
  - The worker reads the document and replaces every detected value: financial, personal, confidential and infrastructure values are redacted, and a credential blocks.
  - If the detector is unsure of anything (a name, an address), or finds a credential, nothing is sent. The task keeps waiting (`FALLBACK_REFUSED`, reason `FALLBACK_NEEDS_REVIEW`) and is escalated instead.
  - A task tries the fallback at most once.
  - The receipt records the copy's fingerprint, and the `REDACTED` event records counts per category, never values.
  - Redaction removes recognisable values only; the rest of the document still goes. The organisation accepts that per workflow, in the trusted file.
- **Schema:** `tasks.fallback` (nullable). Migration `e1f2a3b4c5d6`.
- **Sandbox only:** business hours (Asia/Kolkata, Mon–Fri 09:00–18:00), plus hold limits on `riya-code-review` (30 min, escalate) and `arjun-ticket-triage` (60 min, cancel). Production is unchanged, and no workspace enables `redacted_fallback`.
- **Needs the product owner's decision:**
  - whether to keep business hours and hold limits in the Sandbox and add them to Production;
  - whether to allow `redacted_fallback` at all, and for which workflows.

## Transition plans and deletion requests · Approved 2026-12-02

- `privora/planning.py`. The plan for a provider is computed on each read and stored nowhere. It combines:
  - the newest vendor notice and its preview of the new terms;
  - the affected confidential workflows, with hold limits and alternatives. Each alternative is checked by the engine now, read-only.
  - the last seven days of work, and what is held now;
  - what was already delivered, from the receipts;
  - a quoted sentence when the new terms say they also cover content sent before. The notice preview gains `retroactive`, a deterministic pattern.
- The plan ends in a checklist with statuses. Items: read the new terms, turn off training (with `opt_out_url`), alternatives, hold limits, business hours, people affected, deletion request, decision deadline.
- **Read-only:** a plan changes no claim, approval, task or decision.
- **Deletion requests** (table `deletion_requests`). A draft is written from the receipts: request IDs, times, sizes and SHA-256 fingerprints, never content. It asks for deletion including training data, logs and backups where possible, cites GDPR Article 17 where it applies, and asks for an answer within 30 days.
  - Privora never sends it. A person sends it from their own mailbox and marks it sent, confirmed or refused.
  - Marking it sent sets a follow-up date 30 days later and publishes `deletion.requested`.
- **Registry:** each provider gains optional `privacy_contact` and `opt_out_url` (https only). The Sandbox lists `privacy@<id>.example` for its fictional providers.
- **API:**
  - `GET /api/transitions` and `GET /api/transitions/{id}`: admin session or a read token.
  - `POST /api/transitions/{id}/deletion-requests` and `POST /api/deletion-requests/{id}`: session plus the mutation header.
  - `GET /api/deletion-requests`.
  - `GET /api/continuity`.

## Calendar feed for upcoming terms changes · Approved 2026-12-02

- `privora/calendar_feed.py` writes iCalendar (RFC 5545) with stable UIDs. Events:
  - the effective date of each upcoming change;
  - the review deadline, `review_lead_days` before (default 7);
  - a follow-up 30 days after a deletion request was sent.
- Events carry provider names, dates, a one-line verdict and dashboard links. They contain no terms text and no document names.
- `GET /api/calendar` (JSON) and `GET /api/calendar.ics` (download) need an admin session or a read token.
- **The new access path, the part that needs approval:** `GET /api/calendar/feed.ics?key=...` lets a calendar app subscribe. It is off unless `LIVE_CALENDAR_TOKEN` is set.
  - The token must be 24+ characters and differ from every other secret.
  - A wrong or missing key gets 404.
  - Calendar apps can't send headers, so the key travels in the address. Anyone with the address can read the dates; rotate the token to revoke it.
  - A calendar service in the cloud (Google, Outlook.com) can only reach it through a public address, such as the tunnel in docs/INTEGRATIONS_SETUP.md.

## MCP endpoint reachable through a tunnel (LIVE_MCP_PUBLIC_HOSTS) · Approved 2026-12-02

- **Why:** claude.ai custom connectors, ChatGPT and OpenAI-hosted MCP tools call servers from the vendor's cloud, so they can't reach `127.0.0.1`. The MCP library's DNS-rebinding protection refuses any non-loopback `Host` header (421), so even a tunnel fails today.
- **The setting:** `LIVE_MCP_PUBLIC_HOSTS=<host>[,<host>]` (plain host names, validated) adds those hosts and their `https://` origins to the allowed list. Loopback stays allowed. Unset, nothing changes.
- **Still enforced:** every MCP request still needs an actor's bearer token.
- **Not done:** OAuth, which ChatGPT requires. claude.ai also needs it, unless the organisation has the Request-headers beta.
- **Security notes:**
  - Expose only `/mcp/` through the tunnel. The same port serves the dashboard API.
  - On Team/Enterprise a Request-headers credential is shared by everyone, so they would all appear as one actor.
- **Docs:** `integrations/clients/README.md`.

## PR #8 merge · Approved 2026-12-02

- Naitik approved merging PR #8 (relayed by Sarthak, 2026-12-02). The approval covers:
  - business hours and hold limits;
  - transition plans and deletion requests (table `deletion_requests`, column `tasks.fallback`, migration `e1f2a3b4c5d6`);
  - the calendar feed and `LIVE_CALENDAR_TOKEN`;
  - `LIVE_MCP_PUBLIC_HOSTS`.
- `workspace.redacted_fallback` was not named in the approval, so it stays off in every workspace until it is switched on separately.

## 2026-12-02: Gemini as an alternative model for reading suggestions (C1)

- **Decision (Naitik):** reading suggestions may use Google Gemini instead of Claude. It is set with `GEMINI_API_KEY` (and optionally `GEMINI_MODEL`, default `gemini-3.8-flash`) in the workspace's `.env.<workspace>`.
- **Claude still takes precedence:** if `ANTHROPIC_API_KEY` is also set, Claude is used.
- **Implementation:** the backend only, in `privora/reading_assist.py`, `privora/live_config.py` and `privora/app.py`. It calls the Gemini `generateContent` endpoint over httpx, which is already a dependency, so no new package was added.
- **Unchanged:**
  - The prompt and the output schema are the same as for Claude.
  - Only the provider's public terms are sent.
  - Every suggestion still goes through `verify()`: the topic must be unclear, the reading must be a known value, and the quote must appear word for word in the stored text.
  - Suggestions stay advisory and never change a claim, approval, rule or decision.
- **Labels:** the label names the model that made the suggestion, and the API response includes `provider`.

## 2026-12-02: Request metrics and the Observability page (Brownie Challenge 3) · Proposed, awaiting approval

- **What:** an ASGI middleware (`privora/observability.py`) times every HTTP request an instance serves and keeps per-minute counts, failures and latency samples, plus a log of the last 100 requests. A read endpoint, `GET /api/observability`, makes them available to the dashboard's new Observability page. It is additive and read-only, and it changes no decision.
- **Why approval:** it records metadata about every request, including agents' MCP calls, so it touches the security model.
- **What is recorded:** method, matched route template (never the raw path, query string or body), status code, duration and an anonymous client key.
- **The client key:** an HMAC-SHA-256 of the session cookie, bearer token or client address under a random key made at start-up, cut to 16 hex characters. It can't be reversed into a credential and doesn't survive a restart.
- **Storage:** memory only, bounded: 60 one-minute buckets, at most 5,000 latency samples per minute and 1,000 per route per minute, and a 100-entry log. No database table and no migration.
- **Access:** reading needs the admin session or a read-scoped automation token, like every dashboard read. Each workspace instance measures only itself; nothing is shared between workspaces.
- **The endpoint's own polling:** left out of the figures, and reported as a separate count.
- **Undo:** remove the `add_middleware` line, the route in `privora/app.py`, the module and the page.
