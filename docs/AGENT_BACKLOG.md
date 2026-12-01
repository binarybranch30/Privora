# Agent swarm backlog: next 12 hours

Drawn from `master` at `443425b` (1 December 2026): the team brief, `docs/ARCHITECTURE_DECISIONS.md`, `docs/EDGE_CASES.md`, `docs/SECURITY_MODEL.md` and the code. Each item is meant to be handed to one agent as-is.

**Rules for every agent** (from `AGENTS.md`): read `README.md`, `docs/ARCHITECTURE.md`, `docs/ARCHITECTURE_DECISIONS.md` and `docs/SECURITY_MODEL.md` first. Work on a branch named after the item (`swarm/A1-…`), never on `master`; don't push or merge without a person's go-ahead. Authorization stays deterministic: no model output may ever allow a transfer. Delivery UI is driven by persisted receipts, never timers. Add tests, run `pytest -q`, `npm --prefix frontend run lint` and `npm --prefix frontend run build`, and record what was actually run in `docs/VERIFICATION.md`. Commit with the wHACKiest convention (`<prefix>: <description>`; the hooks in `tools/whackiest` suggest one).

**PO approval** marks items that change a security boundary, the schema or dependencies. Get Naitik's written go-ahead before starting, and record it in `docs/ARCHITECTURE_DECISIONS.md`.

**Lanes** group items that touch the same files. Run items in different lanes in parallel; run items in the same lane one after another.

| Lane | Files it owns |
| --- | --- |
| Engine | `privora/claims.py`, `engine.py`, `policy_state.py`, `registry.py`, `tasks.py` |
| Sandbox content | `workspaces/sandbox*`, `policy_site/`, `privora/processors.py`, `privora/workload.py` |
| Frontend | `frontend/` |
| Ops | `start.*`, `stop.*`, `scripts/`, `render.yaml`, `.github/` |
| Docs | `docs/`, `README.md` (outside the generated block) |
| Integrations | `privora/events.py`, `privora/integrations/`, `integrations/` (n8n templates), the dashboard's Integrations page |

## Priority 1: the offline demo (first 4 hours)

### D1 · Demo-day reliability of the public Policy Sandbox site · Ops · 2 h
**Why.** `render.yaml` runs the judge site on Render's free plan, which sleeps after about 15 minutes idle and resets edits on restart. A judge scanning the QR code mid-demo can hit a 30-second cold start, or edits that vanished.
**Do.** Add a keep-warm (a scheduled GitHub Action hitting `/robots.txt` every 10 minutes during the event window, switchable off), and put the revision store somewhere that survives restarts. Document a 30-second fallback in `docs/DEMO_RUNBOOK.md`: the local site on the laptop plus the hotspot URL. Add a `/qr` page showing the site's URL as a QR code (pure SVG, no new dependency).
**Done when.** The site answers in under 2 s after 30 minutes idle; an edit survives a redeploy; the runbook has the fallback.

### D2 · One-command reset between judges · Sandbox content · 1.5 h
**Why.** Each judge should start from the baseline terms with held work cleared, without restarting anything.
**Do.** A "Reset the Sandbox" action, the API and a passcode-gated button on the policy site, that restores every provider to its baseline revision and, in Privora (admin session plus the mutation header), cancels held Sandbox tasks with reason `SANDBOX_RESET`. Sandbox only (403 in Production). Audit stays intact: tasks are cancelled, not deleted.
**Done when.** After a reset, every service reads "meets your rule" within one check interval, nothing is held, and the history still shows what happened. A test covers the 403 in Production.

### D3 · Per-judge isolation on the policy site · Sandbox content · 3 h · **PO approval**
**Why.** The brief (section 11) asks that simultaneous judges don't interfere; today there is one shared passcode and one shared set of terms.
**Do.** Option A, preferred: short-lived judge sessions, where each judge's edits are tagged with a session code and the dashboard shows which session's terms are live. Option B: a queue, one editor at a time with a visible lock. Write up the choice before building.
**Done when.** Two browsers editing at once can't overwrite each other silently, and the dashboard says whose edit caused a change.

### D4 · End-to-end demo test (Playwright) · Frontend · 3 h · **PO approval** (dev dependency)
**Why.** The redesigned dashboard has no automated tests at all. One broken page on demo day costs more than anything else here.
**Do.** A Playwright suite that starts the stack, then: opens the dashboard; starts the Sandbox team; publishes "may train" on CodePilot through the policy site; waits for the held count to rise and public work to continue; opens the policy change; approves with evidence; asserts held work is released. Run it in CI on pull requests. Screenshots on failure as artifacts.
**Done when.** `npm --prefix frontend run e2e` passes locally and in CI; a deliberately broken page makes it fail.

### D5 · Judge Q&A and runbook refresh · Docs · 1 h
**Why.** `docs/JUDGE_QA.md` and `docs/DEMO_RUNBOOK.md` predate blast radius, Privacy Autopilot, Astitva's dashboard and the Brownie tooling.
**Do.** Update both against what's on `master` (click through the dashboard; don't infer). Add expected questions on: what blast radius can and can't tell you (nothing is recalled); Privacy Autopilot being a preview only (phase 2 not approved); why no language model decides; what the Brownie hooks and README Action do.
**Done when.** Every claim in both docs matches the running product, and each answer cites the file or endpoint behind it.

## Priority 2: features the brief promised (hours 3–10)

### F1 · Policy-aware workflow recovery: approved alternatives · Engine · 5 h · **PO approval**
**Why.** Stage 6 of the brief ("keep authorized work moving") isn't built. Held work only waits or gets cancelled.
**Do.** In the registry, a workflow may list `alternatives` (other providers with the same operation), approved in config. When a task is held, the queue checks the alternatives in order through the same `evaluate()`; if one passes, the task moves with an explicit `REROUTED` event that names both providers and the reason. Never invent a destination; never reroute a task that already reached a receiver; a public task stays where it is. The dashboard shows rerouted work on the policy-change page and the blast radius. Add a Sandbox example (CodePilot → a second code-review service, after S1).
**Done when.** Tests: a reroute happens only to a configured, currently approved alternative; it never happens for an unlisted one; restarts don't duplicate; the receipt names the provider that actually received the work.

### F2 · Four more policy dimensions · Engine · 4 h · **PO approval** (claims and requirements change)
**Why.** The brief (section 12) plans data residency, secondary use, deletion commitments and opt-out applicability; only training, retention, sharing and human review exist.
**Do.** Add `residency` (regions), `secondary_use`, `deletion` (verified or not) and `opt_out` (account-level or not) to `claims.py` with the same rule: a quoted sentence or "unclear", never a guess. Add rule requirements (versioned, as today); readings on the dashboard; the Sandbox baselines updated so they still meet the rule. Start with residency and secondary use if time is short.
**Done when.** Each dimension has positive, negative and ambiguous tests from realistic sentences, the four Sandbox baselines still read `ambiguous: 0` (`python -m workspaces.sandbox.check_baselines`), and existing claims tests pass unchanged.

### S1 · Four more fictional services · Sandbox content · 4 h
**Why.** The brief's catalogue has eight; there are four (CodePilot, FinanceParse, SupportFlow, DocMind). TranslateX, MeetingIQ, VectorVault and MarketForge are missing.
**Do.** For each: full-length terms in `policy_site/baselines/` (all ten sections the brief lists), a processor in `privora/processors.py` with a real result (translation stub with a word map, meeting action items, chunk and index with counts, marketing copy checks), registry entries and workflows for existing employees, and the workload generator using them. Keep them meeting the rule at baseline.
**Done when.** All eight appear in the dashboard, each delivers with a meaningful receipt, `check_baselines` reports `ambiguous: 0`, and the docs list them.

### P2 · Privacy Autopilot phase 2: sanitise in the delivery path · Engine · 5 h · **PO approval** (security boundary)
**Why.** Phase 1 is a preview only. The approved-later plan is to run the same engine between reading a document and delivering it.
**Do.** Per-workflow policy in the registry (off by default). After ALLOW and after reading the document, run `sanitize.assess`: SANITISE delivers the sanitised text, REVIEW holds as `WAITING_REVIEW`, BLOCK refuses. Record categories and counts, never values, in the task event and receipt. The dashboard shows what was removed per request.
**Done when.** Tests show secrets never reach a receiver when the policy says block or redact, and that turning the policy off changes nothing for existing workflows.

### E1 · Public Suffix List instead of the stopgap · Engine (`live_fetch.py`, `discovery.py`) · 2 h · **PO approval** (dependency)
**Why.** EDGE-21 is closed with a hand-made list marked "Pending approval"; the decision record proposes the Public Suffix List.
**Do.** Vendor a pinned copy of the list, or add the dependency, and replace `SHARED_SUFFIXES`, with an update script. Keep every EDGE-21 test.
**Done when.** `acme.gitbook.io` and `someone-else.gitbook.io` are separate sites through the list, not the stopgap, and all edge tests pass.

## Priority 3: robustness and polish (any time, low conflict)

### O1 · Start and stop scripts audit (EDGE area 8) · Ops · 2 h
**Why.** `docs/EDGE_CASES.md` lists area 8 as never checked: start twice, Docker not running, a port in use, a path with spaces. Also, `start.sh` requires Docker; on a Mac without it the stack had to be started by hand with Homebrew Postgres.
**Do.** Test each case on macOS and Windows; fix what fails. Add a supported no-Docker path (a local Postgres URL from the environment, skipping `docker compose`).
**Done when.** Each case has a recorded result in `EDGE_CASES.md`, and `./start.sh --no-docker` works against a local Postgres.

### O2 · Monitor health page · Frontend + small API · 2 h
**Why.** The demo depends on terms being read every few seconds. If the policy site sleeps or a fetch fails, nobody notices until a judge's edit "does nothing".
**Do.** Show per service: last successful read, last attempt, fetch status in plain words, and seconds until the grace period runs out. A banner on the overview when any watched source is stale.
**Done when.** Stopping the policy site shows the banner within one check interval and names the service.

### U1 · Accessibility pass on the redesigned dashboard · Frontend · 2 h
**Why.** Glass surfaces, typewriter titles and motion are easy to get wrong for contrast, focus and screen readers.
**Do.** Audit against WCAG 2.2 AA (contrast in both themes, keyboard paths including the Ctrl/⌘K menu, focus visibility, `aria-live` for the live board, reduced motion respected by the gate scene and typewriter). Fix what fails.
**Done when.** No AA contrast failures in either theme, the full demo flow works by keyboard, and calm motion and reduced motion stop all decorative animation.

### U2 · Phone and projector layouts · Frontend · 1.5 h
**Why.** Judges may open the dashboard on a phone; the demo runs on a projector at low resolution.
**Do.** Check 375 px, 768 px and 1280×720; fix overflow, unreadable text and the gate scene at small sizes.
**Done when.** No horizontal scrolling at 375 px, and every number on the overview is readable at 1280×720 from 3 metres (font size ≥ 14 px).

### C1 · Claude-assisted reading of unclear wording, never deciding · Engine (`claims.py` callers only) · 3 h · **PO approval**
**Why.** The brief (3.2) allows LLM-assisted extraction if it is validated against the source text. Today unclear wording simply waits for a person.
**Do.** When a dimension reads as AMBIGUOUS, optionally ask Claude (`claude-opus-5-5`, structured output) for a suggested reading with the exact quote it relies on. Show it to the reviewer as a suggestion, verify the quote appears verbatim in the policy, and never let it change a claim or decision automatically. Off unless `ANTHROPIC_API_KEY` is set.
**Done when.** Tests: a suggestion with a quote that isn't in the text is discarded; nothing in the engine reads the suggestion; the reviewer sees it labelled as a model suggestion.

### B1 · Brownie tooling: live Claude path and team rollout · Ops (`tools/whackiest`) · 1.5 h
**Why.** The Claude path is tested only with a mock; the README Action's pull requests need a person to approve their CI runs.
**Do.** With a real key, run `suggest` on five real commits and `readme --force` with Claude; record outputs and fix prompt issues. Add the `ANTHROPIC_API_KEY` repository secret, or document why not. Add a CONTRIBUTING note on installing the hooks.
**Done when.** `docs/VERIFICATION.md` has real Claude outputs, and a README Action run with Claude opens a pull request whose sections are accurate.

### T1 · Load and restart soak test · Ops + Engine (tests only) · 2 h
**Why.** The demo runs the Sandbox workload for an hour or more with policy edits in between. Restarts mid-delivery were checked once, by hand.
**Do.** A script that runs the workload at 120/min for 30 minutes, publishes a policy change every 2 minutes, kills and restarts the instance twice, then asserts: no duplicate deliveries (receipts are unique per task), every task final or held with a reason, and held work released after each revert.
**Done when.** The script passes three runs in a row; findings are written up in `docs/VERIFICATION.md`.

## Priority 2b: integrations (n8n, ElevenLabs, email and the rest)

Privora today has one outgoing webhook (`LIVE_ALERT_WEBHOOK`, a single `work_held` event, unsigned) and per-agent MCP tokens. **I1 is the foundation; build it first.** Everything else in this section consumes it. Inbound automations may *trigger* things (a re-read, a review request) but never decide: an email, a webhook or a voice command can't approve a provider or release work on its own.

### I1 · Event hub: typed, signed outgoing events · Integrations · 3 h · **PO approval** (new outbound data flow)
**Do.** `privora/events.py` publishes one typed event for each thing a person or automation would care about: `policy.changed`, `policy.unreadable`, `work.held`, `work.released`, `work.blocked`, `review.needed`, `review.approved`, `approval.withdrawn`, `rule.changed`, `autopilot.blocked`, `notice.received` (see I4). Any number of subscribers in the workspace env file (`LIVE_WEBHOOKS=url|events|secret,...`). Each POST is signed (`X-Privora-Signature: sha256=` HMAC of the body), has an event id for de-duplication, is retried with backoff (3 tries), and lands in a delivery log. Payloads carry ids, counts, quotes and dashboard links, never document contents. Keep `LIVE_ALERT_WEBHOOK` working as a `work.held` subscriber.
**Done when.** Tests: signature verifies; retries happen and stop; a dead webhook never delays a decision; no event body contains document text.

### I2 · Scoped automation tokens for inbound calls · Integrations · 2 h · **PO approval** (authentication change)
**Do.** Admin-created API tokens with scopes (`read`, `refresh`, `review:request`, `tasks:cancel`), hashed at rest, shown once, revocable, every use recorded in the audit with the token's name. No scope can approve terms or change the rule. That stays a signed-in person.
**Done when.** n8n can read status, trigger a re-read and cancel a held task with a token; a token can't approve; a revoked token is refused at once.

### I3 · n8n pack: importable workflows · Integrations · 3 h
**Do.** `integrations/n8n/*.json`, each importable as-is with a README and a screenshot:
1. **Policy change → Slack/Teams/Discord** with the clause diff, held count and an "Open in Privora" button.
2. **Policy change → Jira or Linear ticket** assigned to the service owner, closed automatically on `review.approved`.
3. **Audit mirror → Google Sheets/Notion**: one row per decision event.
4. **Daily digest email**: what changed, what's held, what was approved, sent at 9:00.
5. **Escalation**: `work.blocked` or more than 20 held for 10 minutes → PagerDuty/Opsgenie (or SMS through Twilio).
6. **Vendor-notice inbox (with I4)**: Gmail/Outlook trigger on "privacy policy" / "terms" / "data processing" emails → `POST /api/notices`.
7. **An n8n AI agent governed by Privora**: n8n's MCP Client Tool connected to Privora's MCP endpoint with an actor token, so a non-Claude agent platform submits work through the same gate.
**Done when.** Each template imports into a fresh n8n, runs against the local stack, and the README says which credentials it needs. Workflow 7 shows a held transfer in Privora caused by an n8n agent.

### I4 · Vendor-notice inbox: "we're updating our privacy policy" emails · Integrations + Engine (read-only) · 4 h · **PO approval** (new untrusted input)
**Why.** Providers email customers before terms change, often 30 days ahead with an effective date. Today Privora only notices when the page changes.
**Do.** `POST /api/notices` (automation token, I2) and an optional IMAP/forwarding-address poller accept a notice: sender, subject, body text, received time. Privora matches the sender's registrable domain to a watched provider, pulls out the effective date and any policy link with deterministic patterns (optionally Claude, quotes checked), and then:
(a) re-reads that provider's configured terms page **now**, and never fetches a link from the email that isn't the configured page or on the provider's own domain;
(b) if the email links a "new terms" page on the provider's domain, reads it as a **preview version** and evaluates it against the rule without changing the live decision;
(c) shows "Upcoming change: from 1 January, CodePilot's new terms would hold Riya's pull-request reviews (training: may train)", with the countdown and the affected workflows (blast radius in advance);
(d) emits `notice.received`.
An email never changes a claim, an approval or a decision.
**Done when.** Tests: an unknown sender is recorded but matched to nothing; a link to another domain is never fetched; a preview version never affects tasks; the dashboard shows the upcoming change with its date.

### I5 · Outgoing email: approvals, digests, affected-owner notices · Integrations · 3 h
**Do.** SMTP or a provider API (Resend/SendGrid/SES) configured in the env file. Send: review requests to the service owner with a link to the change page (the link opens the dashboard; approving still needs sign-in); the daily digest; a "your documents went to a service whose terms changed" notice to the people in the blast radius (names and counts, not contents); weekly compliance summary with the audit CSV attached.
**Done when.** Mailpit/MailHog locally shows each email; a test proves no document text is in any email body.

### I6 · ElevenLabs voice: spoken alerts and briefing · Integrations + Frontend · 3 h
**Do.** With an `ELEVENLABS_API_KEY`: generate speech for important events ("CodePilot changed its terms. AI training is now allowed. Twelve confidential requests are held; public work continues.") and play it in the dashboard (opt-in toggle, respects calm motion and mute). A "Brief me" button reads the overview in 20 seconds. Cache audio per event id; text is built from the event fields only (deterministic sentences), so nothing is invented.
**Done when.** In the demo, a judge's edit is announced by voice within seconds of being read; with no key, the toggle explains what's missing; the cache prevents paying twice for the same sentence.

### I7 · "Ask Privora" voice agent (ElevenLabs Conversational AI) · Integrations · 4 h · **PO approval** (new access path)
**Do.** An ElevenLabs agent with **read-only** tools backed by Privora's API (status, held work, last change, why a request was held, blast radius) through a read-scoped token (I2) or a small read-only MCP server. A judge asks "Why was Riya's code held?" and hears the exact clause and rule. No tool can approve, cancel or change anything.
**Done when.** Five scripted questions get correct, quote-backed answers; asking it to approve something gets a refusal that points to the dashboard.

### I8 · ElevenLabs as a monitored provider, with voice data rules · Engine + Sandbox content · 2 h
**Why.** Voice is biometric data. Sending a recording to a voice AI is exactly the kind of transfer Privora should gate.
**Do.** Add ElevenLabs' published terms to Production's checked suggestions (verify the readings by hand as for the others), and a Sandbox service "VoiceForge" (fictional) with a "meeting recordings" workflow, so the demo includes an audio transfer being held when its terms start allowing training on voice data.
**Done when.** Readings for ElevenLabs are recorded in `tests/test_claims.py` style tests from its real sentences; VoiceForge holds and releases like the others.

### I9 · Chat-ops: Slack/Teams interactive approvals · Integrations · 3 h · **PO approval** (approval from outside the dashboard)
**Do.** A Slack app (or n8n relay) posting policy changes with buttons: "Open", "Keep held", "Request approval". "Approve" requires the approver's Privora identity: the button deep-links to the change page, where they sign in and write evidence. Never approve from a button press alone.
**Done when.** The full flow works in a test Slack workspace; the audit shows who clicked what.

### I10 · Compliance and observability exports · Integrations · 2 h
**Do.** Stream decision events as OpenTelemetry logs or to Splunk HEC/Datadog (env-configured); a "SOC 2 / ISO 27001 evidence pack" download (rule versions, approvals with evidence, policy versions with digests, audit CSV, verification notes) as one zip.
**Done when.** The zip opens with an index file explaining each item; a local OTel collector receives decision logs.

### I11 · More ways in for agents · Integrations · 2 h
**Do.** Tested connection recipes in `integrations/clients/` for Claude Desktop, Claude Code, Cursor, n8n (I3.7), LangChain/LangGraph MCP adapters and the OpenAI Agents SDK's MCP support. Each shows an agent submitting a document and getting held. A dashboard "Connect an agent" panel generates the snippet for a chosen actor (token shown once).
**Done when.** At least three clients verified end to end, with screenshots; the snippets match what was verified.

### I12 · Integrations page in the dashboard · Frontend · 3 h (after I1)
**Do.** One page listing every integration (webhooks, email, voice, n8n, tokens) with status, the last delivery and its result, a "Send test event" button, and the delivery log from I1.
**Done when.** A failing webhook shows red with the last error; the test button delivers a signed `test` event.

**12-hour cut for integrations** (two agents): I1 → I3 (templates 1, 4, 6, 7) → I4 → I6 on one agent; I2 → I5 → I12 on the other. I7, I9 and I10 if time remains. Approvals needed early: I1, I2, I4, I7, I9.

## Suggested 12-hour schedule: one agent per lane

| Hours | Engine | Sandbox content | Frontend | Ops | Docs |
| --- | --- | --- | --- | --- | --- |
| 0–4 | F2 (after approval) | D2, then S1 | D4 | D1, then O1 | D5 |
| 4–8 | F1 (after approval) | S1 (cont.), D3 | O2, U2 | T1 | B1 |
| 8–12 | P2 or C1 (after approval) | baselines for F2 | U1 | E1 (after approval) | final doc pass |

Integrations run as a sixth and seventh agent alongside these lanes (see the 12-hour cut above).

Get the approvals (D3, D4, F1, F2, P2, E1, C1, I1, I2, I4, I7, I9) from Naitik in the first hour so no lane waits. If F1 or F2 isn't approved, that lane takes C1, then T1.
