# Verification

What has actually been run, and what it showed. Re-run the checks before every handover:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend run build
.\.venv\Scripts\python.exe -m workspaces.sandbox.check_baselines
```

## Automated tests (124, all passing on 30 November 2026)

| File | Covers |
| --- | --- |
| `tests/test_claims.py` | The claims reader on phrase tables for all four topics, negation scope, definitions and pointers, headings, worst case, the meaning digest, and 32 sentences copied from real published terms with the reading a careful person gives them |
| `tests/test_workspace.py` | End to end with real vault and receiver subprocesses: hold and resume, carry-forward, unclear wording, the grace period for unreadable terms, reviewer approval, idempotent submission, crash recovery without resending, per-actor MCP authorization, registry sync, database naming, adding and removing providers, and discovery's sure / not-sure paths |
| `tests/test_discovery.py` | Discovery on a fake company site: picks the data processing terms over a consumer policy, ignores blog, careers and applicant pages, asks when only a general privacy policy exists, rejects non-public addresses |
| `tests/test_sources.py` | The hardened fetcher: allowlist, redirects, robots.txt, public-address pinning, size and type limits, the loopback fixture |
| `tests/test_policy_site.py` | Publishing on the Policy Sandbox site changes what Privora reads; every suggested edit changes the outcome |
| `tests/test_production.py` | Production's agent, workflows and documents; what the stand-in code reviewer finds, including SQL built from strings |
| `tests/test_privora.py` | Engine decisions and malformed extraction |

`check_baselines.py` confirms the four Sandbox baseline policies meet the rule with no unclear wording.

## Real provider terms (30 November 2026)

The readings of 13 published business, API and AI-data pages were compared by hand with their text: Anthropic commercial terms, OpenAI API data controls, Google Vertex AI data governance, Azure OpenAI data privacy, Perplexity enterprise terms, Notion AI security practices, Slack privacy principles, Atlassian Intelligence, Figma AI terms, Dropbox AI principles, DeepL Pro data security, Cursor privacy policy and Linear's DPA. Every misreading found was fixed as a general rule, and the sentence was added to `tests/test_claims.py`. These are the suggestions offered in the dashboard. Readings of other pages are automatic and show the sentence they came from.

## Discovery from a homepage (30 November 2026)

| Entered | Result |
| --- | --- |
| openai.com | Tracked API data controls (developers.openai.com) |
| anthropic.com | Tracked commercial terms |
| notion.com | Tracked Notion AI security practices |
| slack.com | Tracked AI principles |
| cursor.com | Tracked enterprise privacy and data governance |
| perplexity.ai | Tracked the DPA |
| linear.app | Tracked the AI addendum |
| mistral.ai | Tracked the DPA (legal.mistral.ai) |
| figma.com | Tracked a dated DPA page; a newer DPA would need re-adding |
| zoom.us, deepl.com | Not sure: asked the administrator to choose |
| vercel.com, cohere.com, github.com | No page stating the four topics found: asked |
| dropbox.com | The site was rate-limiting requests at the time |

## Live end-to-end runs on the Sandbox

- 29 November 2026: a FinanceParse edit to 365-day retention held only Priya's confidential invoices (`RETENTION_EXCEEDS_LIMIT`) while everything else was delivered; reverting carried the approval forward and the held work was delivered. A CodePilot training edit held Riya's confidential code reviews while about 100 other deliveries continued; reverting resumed all 10 held items.
- 30 November 2026, policy site killed mid-workload (before the grace period existed): within one 4-second check, 20 confidential requests were held (`POLICY_UNAVAILABLE`) while 6 public requests were delivered. After restarting the site all held work was delivered. No delivery lacked a receipt.
- 30 November 2026, the same drill with the grace period: for 30 seconds without the site, 21 confidential and 9 public requests were delivered on the last version read, none held, every delivery with a receipt. The trace read "version 3, read just now; latest read failed (fetch failed), using the last version read". The grace-period expiry is covered by `test_unreadable_terms_keep_the_last_decision_for_the_grace_period`.
- 30 November 2026, Sandbox instance killed mid-workload and restarted 5 seconds later: agents reported "Gateway unavailable", reconnected on their own and continued; afterwards no task was left running and every delivery had exactly one receipt. No request happened to be mid-delivery at the moment of the kill, so the live run did not exercise the never-resend path; the automated recovery test does.

## A real agent in Production (30 November 2026)

Claude Code 2.1.332, connected to `http://127.0.0.1:8001/mcp/` with the `claude-code` actor's token (headless, with a one-off MCP config), was asked in plain words to send `order_service.py` and the public HTTP client example for code review. It called Privora's tools and reported: the public example was delivered and reviewed with 0 findings; `order_service.py` (confidential) was not sent and is waiting for review because Anthropic's published terms state no retention commitment (`MISSING_RETENTION`). Anthropic's terms were left unapproved so the approve-and-release step can be shown live; that path is covered by `test_reviewer_can_attest_and_release`.

## Launcher

`start.cmd` was run on the development machine from a stopped stack, as a restart over a running stack, and with its output piped; `stop.cmd` stopped every component. Both workspaces answered through the dashboard proxy with the automatic local sign-in.

## Production terms

All Production providers are read from their live public websites. Automatic approval is on (1 December 2026), and none of the 14 real providers qualified: each page leaves at least one of the four topics unstated.

## Backend gaps: tasks A–F (1 December 2026)

Run in a Linux cloud container (Python 3.12 via uv, Node 22, Docker 29 with `postgres:17-alpine`), on branch `astitva/backend-gaps`.

**Checks before every commit:** `uv run pytest -q`, `npm --prefix frontend run lint`, `npm --prefix frontend run build`, all passing each time. Final run: **143 tests passed** (124 before this work), lint clean, build succeeded. The frontend was not changed.

| Task | Tests added |
| --- | --- |
| A. LLM code removed | `test_no_language_model_settings_or_extractor_remain`: `ChatExtractor` and the `chat_*` settings are gone, every monitor export still imported elsewhere remains, an old `LIVE_LLM_URL` line is ignored. `grep -rniw "llms\?\|chat_url\|ChatExtractor" privora/` now finds only the regex word lists in `claims.py`. (The literal `grep -ri "llm" privora/` also matches `re.fullmatch` in several files, because "fullmatch" contains "llm"; none of those is model code.) |
| B. Who processed a delivery | `test_delivery_reports_who_actually_processed_the_document` (Production: `get_task_status`, `list_my_tasks` and the dashboard API say "Privora local stand-in", `left_this_machine: false`; a held task has no `delivery`; the tool description names `delivery.handled_by`), `test_sandbox_delivery_names_the_fictional_service` |
| C. Withdraw an approval | `test_reviewer_can_withdraw_an_approval` (approve → confidential delivered → revoke → new confidential waits while public work and the other provider continue → re-reading the same terms keeps it withdrawn → approve again → delivered; 409 with nothing to withdraw and when already withdrawn, 404, 422, 403 without the mutation header, 401 without a session), `test_withdrawn_approval_is_not_restored_automatically` (Sandbox: a reworded version with the same meaning is neither carried forward nor auto-approved; the other provider's automatic approval is untouched) |
| D. Audit export | `test_audit_export_for_auditors`: one held (`TRAINING_ALLOWED`) and one delivered task with the right reasons in CSV and JSON, UTF-8 BOM and CRLF, attachment filename, a formula-looking title neutralised, JSON events with traces, newest-first cap, 422 for an unknown format, 401 unauthenticated |
| E. Anthropic receiver | `tests/test_anthropic_receiver.py` (8 tests, fake HTTP transport only: request shape and headers, an instruction per processor, success stores the API text once per request ID and reports "Anthropic API" / `left_this_machine: true`, timeout and HTTP errors fall back and say "Privora local stand-in (Anthropic unavailable)", no key and refusals are reported), plus `test_anthropic_receiver_without_a_key_falls_back_and_says_so` (real receiver subprocess) and `test_anthropic_settings_come_from_the_workspace_env_file` (the key is not in the settings' repr). **The real Anthropic API was not called**: no key was available, and this container's network blocks the host. |
| F. Hold alerts | `test_a_policy_change_that_holds_work_is_announced_once`, `test_a_failing_webhook_never_affects_decisions`, `test_alert_webhook_must_be_https` (fake transport) |

**Live run of the whole stack (`./start.sh --no-browser`)** in the same container: the policy site, both instances and the dashboard started. Production could not read anthropic.com or docs.github.com from this container (`FETCH_FAILED`, the network policy), so confidential Production work waited (`POLICY_UNAVAILABLE`), as designed.

- Sandbox workload at 120 requests/min: 49 tasks delivered in 25 s, each with `delivery.handled_by: "fictional service (local)"`, none delivered without a receipt, no `delivery` on undelivered tasks.
- `POST /api/services/codepilot/revoke`: 200, then 409 on a second call. Over the next 25 s, 14 CodePilot confidential tasks waited (`AWAITING_REVIEW`) while 6 CodePilot public tasks and 27 tasks to the three other providers were delivered; the others stayed `APPROVED`. The service detail showed version 1 `REVOKED` and the `REVOKED` review. Re-approving released all of them (45 CodePilot tasks delivered).
- Production through a real MCP client with the `claude-code` token: the two public documents were delivered with `delivery.handled_by: "Privora local stand-in (Anthropic unavailable)"` and `left_this_machine: false`; the three confidential ones waited with `delivery: null`.
- `GET /api/audit/export` on both instances, directly and through the dashboard proxy (`/api/ws/sandbox/audit/export`): CSV with BOM and `attachment; filename="privora-<workspace>-audit-2026-12-01.csv"`, rows newest first, JSON with events and traces; 401 without a session, directly and through the proxy. Re-run after the last code change: Sandbox 348 rows, Production 10.
- Webhook: with `LIVE_ALERT_WEBHOOK` pointing at a local receiver, a CodePilot training edit published on the Policy Sandbox site produced exactly one POST ("Privora is holding 1 confidential task for CodePilot. AI training: never used for training → may be used for training"), although five tasks were held. Reverting on the site released all held work, and no further alert was sent.

## Rule editing and automatic approval in Production (1 December 2026)

Branch `naitik/rules-and-auto-approve`, merged to `master` as `e415ed9`. `pytest -q`: 145 passed; lint and build clean. `test_admin_edits_the_rule_as_new_versions` covers a stricter rule (an automatic approval withdrawn, a reviewer's approval kept, confidential work held, public delivered), a looser rule (re-approved, held work released), bad input (422), missing header (403), unchanged rule (409), no session (401), and versions surviving a restart. Live: the migration applied to both databases; with automatic approval on, none of the 14 Production providers qualified (each leaves a topic unstated).

## Edge-case fixes (1 December 2026)

Branch `fix/edge-cases`: `master` plus the audit branch (`5202c0c`), then fixes from three parallel workstreams merged together (see `docs/EDGE_CASES.md` → Fixed for commits).

- Baseline after merging the audit: `pytest -q` 179 passed, 56 xfailed, exit 0.
- After all fixes: **236 passed, 0 xfailed, exit 0**. `python -m workspaces.sandbox.check_baselines`: all four baselines `ambiguous: 0`. `npm --prefix frontend run lint` clean; `npm --prefix frontend run build` compiled.
- All 85 tests in `tests/test_claims.py` (including the real-provider sentences) pass unchanged; only xfail markers were removed from the edge tests.
- The stored current version of every enabled Production provider was re-read with the new reader and compared with the stored claims: 13 of 15 unchanged; Linear sharing "not stated" → "service providers only" (its DPA's sub-processor clause) and YouTube human access "no human access" → "not stated" (the old reading came from a sentence about content flagging). Both are corrections. Stored claims were not rewritten.
- The new page reader (EDGE-23) produced byte-identical text for the four Sandbox baselines rendered through the Policy Sandbox site.

## Command centre UI (1 December 2026)

Branch `ui/command-centre` (`05fde4a`), merged into `fix/edge-cases` as `66fcac8`, then `master`.

- On the merged tree: `pytest -q` **236 passed**; `npm --prefix frontend run lint` clean; `npm --prefix frontend run build` compiled (routes `/[ws]` and its six sections).
- Ran the new UI with `next dev` on 127.0.0.1:3001 against the live Production (8001) and Sandbox (8002) instances, using the loopback session. Headless Chrome (Playwright, SwiftShader WebGL) captured all seven pages in both workspaces at 1440×900 and 390×844.
- Found and fixed from those runs: the live feed and 3D pulses ignored `/api/events` (the response is `{events, cursor}`, not a list); core readouts were clipped at the canvas edge and overlapped the status text; tabs stretched full width; horizontal overflow at phone width. After the fixes a DOM probe found no element overflowing the viewport at 390 px on the pages it checked.
- Not exercised in a browser from the new UI: approving, withdrawing, cancelling and editing the rule (same endpoints and payloads as before, covered by the backend tests). The final visual pass of the phone screenshots after the last fixes was stopped before it finished. In `next dev`, changing route while a 3D scene is mounted logs React's "synchronously unmount a root" warning (from drei's HTML labels); pages keep working.

## Offline polish: MCP dry run and dashboard actions (1 December 2026)

Branch `naitik/offline-polish`.

- `pytest -q`: **238 passed** (two new: `test_agents_can_check_a_transfer_without_sending_it`, `test_mcp_tools_declare_what_they_do`). `npm --prefix frontend run lint` clean; `npm --prefix frontend run build` compiled.
- Clicked through the dashboard in headless Chrome against the live Sandbox (fictional data): withdrew CodePilot's approval (it moved to review), started the simulated team for a minute, cancelled one held request from its drawer (status Cancelled), paused the team again and re-approved CodePilot with evidence (status `APPROVED`). Downloaded both audit exports through the dashboard (`attachment; filename="privora-sandbox-audit-2026-12-01.csv"` and `.json`). The rule editor's save was intercepted in the browser, so no rule version was created; the request it sent had every field `POST /api/rules` requires, with the toggled value.
- `check_transfer` and the tool annotations are covered by the tests above; the running workspaces were started before this change and pick it up on their next restart.

## Adversarial policy rewrites (1 December 2026)

Branch `naitik/offline-polish`. `tests/test_adversarial_policies.py`: 385 passed (48 rewrites × 4 baselines × rendered and plain text, plus the baselines); with the previous `privora/claims.py` restored, 84 failed. Full `pytest -q`: **623 passed**. `python -m workspaces.sandbox.check_baselines`: all four `ambiguous: 0`. Re-reading the stored current terms of all Production and Sandbox providers with the old and new reader (through each instance's API): no reading changed. Details in `docs/EDGE_CASES.md` → Adversarial rewrites. The running instances use the new reader after their next restart.
## Plain dashboard rebuild (1 December 2026)

Branch `redo-frontend`, run on macOS against Postgres 17 (Homebrew, port 25439) instead of Docker.

- Before changes: `pytest -q` **236 passed**. After: **238 passed** (new: `test_change_groups_held_work_and_can_cancel_it`, `test_activity_counts_decisions_per_minute_and_marks_changes`). `npm --prefix frontend run lint` clean; `npm --prefix frontend run build` compiled all routes.
- Ran `next dev` on 127.0.0.1:3000 against the live Sandbox (8002) and Production (8001) instances with the loopback session, and checked every page in a browser at 1440×900 (light and dark) and 375×812. At 375 px no page scrolled horizontally on the pages probed (Home, a change).
- End to end in the Sandbox, with the team running: published edits on the Policy Sandbox site and watched the dashboard react. CodePilot "may train" → Breaks your rule, confidential requests held, public SDK review delivered; restoring the terms carried the approval forward and released every held request. DocMind vague retention → Unclear wording, held; approved from the change page with evidence → resolved, held work delivered. SupportFlow partner sharing → detected in about 12 s, hero, attention list, traffic map and guided test updated; restore → toast "SupportFlow published version 3 · Meets your rule". All three providers were restored to their baselines afterwards.
- Not exercised in the browser: editing the rule, withdrawing an approval, removing a Production provider, the "cancel held requests" button (the endpoint is covered by the new backend test). Dot animation in the traffic map was verified by counting created dots and event totals with the page forced visible; the pane was not on screen, so the motion itself was not watched.

## wHACKiest tooling (1 December 2026)

Branch `brownie/whackiest-tooling`, from `master` at `4b14ecb`.

- `pytest -q tools/whackiest/tests`: **32 passed**; the full suite on this branch: **655 passed**. The tests build real git repositories in temporary folders: each of the nine categories, a mixed change reported with its secondary category and split, the installed hooks end to end (a `-m` message gets its prefix, a conventional message is kept, `--no-verify` bypasses, an existing hook still runs), the editor template, `commit-msg` rejection, Claude answers used when valid and ignored when not (mocked), and README plans for web app, AI/ML, fintech and developer-tool repositories, including preserved hand-written sections and no rewrite when nothing changed.
- The CLI was run with macOS's system Python 3.9 (`/usr/bin/python3`). On this repository `readme --profile` found the routes, the nine MCP tools, the stack and the docs, and classified Privora as a security project; the generated section adds only what the README lacked (project profile, how enforcement works, features).
- The branch's own four commits were made through the installed hooks: `pre-commit` printed its suggestion and `commit-msg` accepted each reviewed message.
- Not exercised: the Claude path against the live API (no key on this machine; covered with a mocked response), and the Action on GitHub until this branch is pushed.

## Final offline build: task-led dashboard, blast radius, Brownie tooling (1 December 2026)

Branch `integrate/offline-final` = `master` + Sarthak's `redo-frontend` (PR #2, frontend taken as he wrote it) + the blast radius endpoint (`naitik/blast-radius`, panel rebuilt in the new dashboard) + Sarthak's `brownie/whackiest-tooling` (PR #3) with the Windows hook fix.

- `pytest -q`: **658 passed** (includes `test_blast_radius_says_exactly_what_left_under_each_version` and Sarthak's activity and grouped-hold tests). `pytest -q tools/whackiest/tests`: **32 passed** on Windows (30 before the fix). `npm --prefix frontend run lint` clean; `npm --prefix frontend run build` compiled with TypeScript.
- Blast radius checked in headless Chrome against a copy of the live databases (separate Postgres container, separate ports): the CodePilot service page showed the map, 1,771 confidential deliveries of 3 documents by one agent, 5.0 MB, and all 14 terms versions; the v13 → v14 change page showed "nothing to follow up" (no confidential delivery under v13).
- Brownie hooks on Windows: a plain commit message became `checkpoint: handle an empty cart`; a `feat:` prefix was replaced by the classified `scribble:`. The README generator (rules only) classified Privora as a security project.

## Dashboard: blast-radius UI merged with Astitva's redesign (1 December 2026)

- `npm --prefix frontend run lint` clean; `npm --prefix frontend run build` compiled with TypeScript; `pytest -q` re-run (backend unchanged).
- Headless Chrome against a copy of the Sandbox database (separate Postgres container and ports): overview with the gate scene, and the CodePilot service page with the blast radius map, in both themes. The map, totals and per-version history follow the theme; no page errors.
- While porting the redesign onto the task-led UI earlier the same evening, its gate scene was found to poll 200 tasks every 5 seconds (about 1.8 s per call on the Sandbox, blocking the instance); that port was not kept. In `next dev` all pages are slower because they compile on demand; judge speed on a production build.
- Each admin sign-in holds one of 32 in-memory sessions per instance for 8 hours; many fresh test browsers exhaust them (HTTP 429 "Too many sessions") until the instance restarts.

## Privacy Autopilot, phase 1 (1 December 2026)

- `pytest -q tests/test_sanitize.py`: 27 passed (samples, consistent tokens, no masking of secrets, destination and agent overrides, reviewer confirm/dismiss, review cannot lift a block, Luhn and IBAN checks, eleven supported patterns, four look-alikes that must not match, overlap resolution, positions matching the sanitised text). `test_privacy_autopilot_preview_keeps_no_raw_text`: the session history contains none of the text or detected values; bad input returns 422, missing header 403, no session 401.
- Headless Chrome against a copy of the Sandbox database: the developer sample returned BLOCK, the internal document BLOCK (it contains an API key), the customer-support sample REVIEW (a name is a guess) and SANITISE after confirming the name, with `[PERSON_01] … [ACCOUNT_ID_01] … [EMAIL_01] … [PHONE_01]`; history showed four sessions; both themes rendered with no page errors.
- File upload (same evening): a fictional 5-line `customer_export.csv` was uploaded through the page in headless Chrome. The scan found 13 findings and returned REVIEW (three guessed names); the card moved travel → check → hold into the review tray. After confirming the names the decision was SANITISE, the card reached the destination, and `customer_export.sanitised.csv` downloaded as valid CSV with every name, email, phone, account and card number tokenised. History recorded `source: file` and `file_type: csv`, not the file name.
- Performance: a 200,000-character file with 10,000 findings took 16 s before the change (all-pairs overlap check, positions re-summed per finding) and 0.17 s after; `test_a_large_file_full_of_findings_stays_fast` guards it.


## README generator: reading what the code does (1 December 2026)

Branch `fix/readme-generator`, from `master` at `443425b`.

- Why: the generated README listed the wHACKiest tool's own commands as Privora features, mixed the internal vault and receiver MCP tools in with the agent-facing ones, listed the first six API routes alphabetically (Privacy Autopilot didn't appear), and counted the Sandbox's synthetic documents in `workspaces/` as Privora's API.
- Change: `tools/whackiest/whackiest/codemap.py` parses Python with `ast` (module docstrings, route handlers, `FastMCP` servers and their tools' titles, argparse help) and keeps tooling, tests, scripts, migrations, docs and fixtures out of the product's features; `.whackiest.json` excludes `workspaces/`. Features are grouped by server, by app and by API area; doc-backed sections summarise each heading with its first sentence.
- `pytest -q tools/whackiest/tests`: **36 passed** (4 new: tooling and fixtures ignored, tools grouped by server with titles, API areas described by their module, doc summaries, config `exclude`, richer facts for Claude). Run with macOS's Python 3.9 against this repository: the output names the six agent-facing tools, the vault and receiver servers separately, the Privacy Autopilot API, the Policy Sandbox's routes as their own app, and how to run `privora.live_setup`.
- Not exercised: the Claude path against the live API (no key on this machine).

## Sandbox content lane: nine services, reset between judges, durable policy site, QR, ElevenLabs (1 December 2026)

Branch `claude/swarm-sandbox-c1f71d`, from `ac83da8`. Backlog D1 (policy-site half), D2, D3 (behind a switch, proposed), S1 and I8. Run on macOS with Python 3.12 (`uv sync --locked`), SQLite for the test databases as the suite uses them (`TEST_DATABASE_URL` set to a local Postgres database, which the suite does not read).

- `pytest -q`: **1217 passed, 8 xfailed** (691 passed before the change). The growth is mostly `test_adversarial_policies.py`, which runs every hostile rewrite against every baseline and now covers nine (865 passed). New files: `tests/test_sandbox_services.py` (19), `tests/test_policy_site_ops.py` (17), `tests/test_elevenlabs_terms.py` (9 passed, 8 strict expected failures).
- `python -m workspaces.sandbox.check_baselines`: all nine baselines meet the rule, `ambiguous: 0`. The checker had a hard-coded `D:\` path and failed outside Windows; it now reads the published page text and the rule from `workspaces/sandbox.toml`.
- End to end in-process (`test_new_services_deliver_hold_and_reset_like_the_others`): a Sandbox instance built from the real `sandbox.toml` reads all nine services from the Policy Sandbox app, delivers every TranslateX, MeetingIQ, VectorVault, MarketForge and VoiceForge document through real vault and receiver subprocesses with a receipt per task, holds Rahul's recording after a VoiceForge "voice data to train" edit while public and other work is delivered, then the site reset plus `POST /api/sandbox/reset` cancels it with `SANDBOX_RESET`, keeps its events, leaves nothing held and every service approved, and the same recording is delivered again. `POST /api/sandbox/reset` returns 403 in Production and without the mutation header, 401 without a session.
- Failure paths found by the new tests and fixed: `chunk_index` looped forever with zero overlap; VectorVault's baseline stated retention twice, so an attacker rewriting the retention section still passed (10 adversarial cases) until the second statement was reworded.
- QR codes decoded with Chromium's `BarcodeDetector` in the built-in browser (site on port 3120, files on 3121): the four `/qr.svg` targets decoded to their exact addresses, and 28 codes covering every version 1-10 at its capacity limit and all eight masks decoded exactly. Unit tests check finder, timing, format-information BCH and version-information structure. `/qr` and the judge-session editor were checked visually at 375 px.
- ElevenLabs: Privora's own fetcher and discovery read `elevenlabs.io` on 1 December 2026 (privacy policy, terms of use, DPA). Readings were checked by hand; the privacy policy's overall reading matches (training permitted, including speech and audio; partners; indefinite retention; human review not stated), so it is the suggested page. Recorded misreadings: two collection sentences and a third-party-content sentence read as sharing with partners, the terms' training opt-out sentence not read, the DPA's moderation-team access read as "no access", and "recordings", "transcripts" and "listen" not recognised as customer data or human access.
- `npm --prefix frontend run lint` clean and `npm --prefix frontend run build` compiled (one line added to the Production suggestions).
- Not run: the reset command against a running stack (its HTTP calls are tested against mock servers and the endpoints in-process); a Render deploy with a persistent disk (restart survival is tested by reopening the same database file); the Render free plan's cold start (keep-warm is the Ops lane's).

## Engine lane: F2, F1, C1, E1 (1 December 2026)

Branch `claude/swarm-engine-eec6bd`, from `ac83da8`. All four items are proposed and off by default (see their records in `docs/ARCHITECTURE_DECISIONS.md`). Run on macOS against Homebrew PostgreSQL 17 (`TEST_DATABASE_URL` pointing at a dedicated `privora_test_engine` database), Python 3.12 from `uv sync --locked`.

- Baseline before any change: `pytest -q` **691 passed**.
- After all four: `pytest -q` **834 passed**; the same with `PRIVORA_PUBLIC_SUFFIX_LIST=1` (E1 on) **834 passed**, so every EDGE-21 test passes through the Public Suffix List too. Existing claims tests (`test_claims.py`, `test_edge_claims.py`, `test_adversarial_policies.py`, `test_policy_site.py`) pass unchanged.
- New tests: `tests/test_extended_dimensions.py` 82 (F2: positive, negative and unclear sentences per topic, fingerprints unchanged when not enforced, holds and releases on residency, dashboard rule, backfill of older versions, a withdrawal surviving a rule change, checked to fail without the fix); `tests/test_reroute.py` 16 (F1: only to a listed alternative the engine allows now, never unlisted, stale or unapproved, never public work, never after a receipt or for interrupted work, capped, two restarts with no duplicate task, event or receipt); `tests/test_reading_suggestions.py` 21 (C1: invented quotes discarded, nothing that decides imports the module, held work stays held, label shown, off without switch or key; the Anthropic client is mocked); `tests/test_public_suffix.py` 24 (E1: gitbook tenants separate through the list, wildcard, exception and IDN rules, tampered copy refused, update script `--check`).
- `python -m workspaces.sandbox.check_baselines` (now finds the baselines relative to the repository): all four baselines `ambiguous: 0` across all eight topics, and they still meet the Sandbox rule.
- `python scripts/update_public_suffix_list.py --check`: OK, version `2026-11-30_18-44-25_UTC`, commit `38e0f384d199`. The list was downloaded once from https://publicsuffix.org/list/public_suffix_list.dat; the update path itself (download and rewrite) was not re-run.
- Not run: no real Anthropic API call (no key; the `anthropic` package was not installed because a new dependency needs approval). `frontend/` was not touched, so lint and build were not re-run. No live servers were started.

## Integrations A: event hub, automation tokens, n8n pack, vendor notices (1 December 2026)

Branch `claude/swarm-integrations-a-5c55be`, from `fix/readme-generator` at `ac83da8`. All three switches (`LIVE_EVENT_HUB`, `LIVE_AUTOMATION_TOKENS`, `LIVE_NOTICES`) are off by default and await approval.

- `pytest -q` (macOS, Python 3.12, uv): **746 passed** (691 before this branch). New: `tests/test_events.py` 13, `tests/test_tokens.py` 6, `tests/test_notices.py` 24, `tests/test_n8n_pack.py` 12. They run the real app on SQLite with real vault and receiver subprocesses, a recording fake fetcher and a recording webhook transport.
  - Events: signatures verify and fail on any change; JSON re-serialised compactly gives the signed bytes; retries 503/500/200 (3 attempts, same event id), always 500 (stops at 3), 404 (no retry), connection refused (3); a webhook that hangs for an hour leaves 10 decisions unaffected (under 5 s, held and delivered as expected); with the hub off nothing is sent even with `LIVE_WEBHOOKS` set; `LIVE_ALERT_WEBHOOK` gets its original unsigned body as a `work.held` subscriber; no webhook body or in-process envelope contains any vault document's text, a sanitiser preview's secrets, or a `content`/`body`/`document_text` key across a full hold-and-release run.
  - Tokens: shown once, stored only as a hash; each scope allows only its routes; a token with every scope is refused on review, revoke, rule change, providers, token management, integration settings, the workload, Privacy Autopilot previews and `/mcp/`; a revoked token is refused on the next request; allowed and refused uses are audited with the token's name.
  - Notices: effective-date extraction (11 cases, including "last updated" ignored, impossible dates, yearless dates); an unknown sender fetches nothing; six look-alike or other-domain links are never fetched; a preview of same-domain new terms says `WOULD_HOLD` with the affected workflow while the service, its versions and confidential work stay unchanged; an off-domain final URL is discarded; duplicates, the 30-second re-read guard, `LIVE_NOTICE_SENDERS`, a shared sender domain, past dates, tokens; the IMAP poller against a fake mailbox.
  - n8n pack: all seven files are well-formed workflow JSON with no secrets; every Code node's JavaScript ran in Node.js 26 against real Privora events and API responses; the n8n-style signature check (HMAC of `JSON.stringify(JSON.parse(body))` in Node) matched every real delivery; `verify_receiver.py` accepted real signed events over a real socket and refused a wrong secret with 401 (not retried).
- Migration `d8e9f0a1b2c3` on PostgreSQL 17 (`privora_test_int_a`, 127.0.0.1:25439): upgrade to head, `alembic` autogenerate comparison shows no difference for the four new tables, downgrade to `c4e5f6a7b8c9` and upgrade again.
- Real-process smoke run (ports 3150–3152, throwaway workspace `inta` with its own database and role, dropped afterwards): `uvicorn privora.app:app_factory` loaded the new settings from an env file; the Policy Sandbox site served CodePilot's terms over the local fixture TLS; `verify_receiver.py` received and verified `test`, `policy.changed`, `review.needed`, `work.held`, `notice.received`, `policy.changed` and `review.approved`. A real MCP client with Riya's actor token submitted a confidential document after "may train" was published and it was held (`TRAINING_ALLOWED`); a `tasks:cancel` token cancelled it; a `read` token was refused on refresh (403) and a `refresh` token on review (401); a notice from `legal@codepilot.example` matched through `LIVE_NOTICE_SENDERS`, re-read the configured page, refused `evil.example` and appeared in `/api/notices/upcoming`. That run found the effective-date quote running on into a following URL; fixed and covered by a test.
- Not run: a real n8n (none available, so node type versions and parameter names are unverified), Slack, Linear, Jira, Google Sheets, PagerDuty, Twilio, Gmail, a real IMAP server or Anthropic. The frontend was not touched, so `npm run lint`/`build` were not re-run for this branch.

## Integrations B: email, spoken alerts, voice agent tools, Slack, exports, client recipes (1 December 2026)

Branch `claude/swarm-integrations-b-bbf3f7`, from `ac83da8`. macOS, Python 3.12 (`uv sync --locked`), SQLite test databases as in the rest of the suite.

- `pytest -q`: **713 passed** (691 before; 22 new in `tests/test_integrations_{email,voice,chatops,exports,clients}.py`). `npm --prefix frontend run lint` clean; `npm --prefix frontend run build` exit 0.
- No document text leaves through an integration: the tests plant canary strings in every vault document and check every email (all decoded parts and the CSV attachment), every spoken sentence, the decision log, the OTLP payloads and every file of the evidence pack, plus every string the receivers produced from those documents.
- Email (I5) against a real SMTP sink on a local socket (`privora/integrations/devsmtp.py`, standard library; stands in for Mailpit, which wasn't installed): review request, two blast-radius notices (owners, and Ana with only her documents), digest, weekly summary with the audit CSV byte-identical to the dashboard export, test message. Failure paths: email off (409 naming the missing settings), server down (502; held work stays held), wrong SMTP password refused (the password appears in no response), STARTTLS required for a non-local server, header injection through names, HTML escaping. The sink was also run from the command line on port 3161 and saved a sent message as an `.eml` file. No real mail provider was used.
- Spoken alerts (I6) with ElevenLabs' API mocked (`httpx.MockTransport`): request shape (`POST /v1/text-to-speech/{voice_id}`, `xi-api-key`, `model_id`, `output_format=mp3_44100_128`), one paid request per sentence (cache; four concurrent requests pay once; an alert keeps its first sentence as more work is held), the brief within 55 words, no key (409, explained), 401/429/500/non-audio/oversized/unreachable (no key in any error, nothing cached). In the browser (Next dev on 3160, a scratch instance on 3162 with a local tone generator instead of ElevenLabs): switching alerts on, then changing CodePilot's terms, fetched and played the new alert's audio within one 4-second poll with the sentence as a caption; "Brief me" played and showed the briefing; no playback error. **Not verified with a real ElevenLabs key.**
- Voice agent tools (I7, proposed): five scripted questions answered from a real workspace (status, held work, last change with the published wording, "why was Ana's code held" with the rule and clause, blast radius); `request_action` and `approve`/`cancel`/`revoke`/`review`/`rules` refused; database unchanged after every call; off by default (404), wrong token 401, the token refused on `/api/overview` and `/mcp/`, rate limit 429. Also run over HTTP against the scratch instance: "why_held Riya" returned the clause and rule. **The ElevenLabs agent in `integrations/voice-agent/` was not created or run** (no account).
- Slack (I9, proposed) with Slack mocked: one Block Kit message per change with Open / Keep held / Request approval (no approve action); callbacks refused when unsigned, signed with another secret, older than five minutes or tampered; replays ignored; malformed payloads, unknown actions, unknown changes and other workspaces' buttons 400; clicks recorded with the Slack user (JSON lines and status endpoint); replies only to `hooks.slack.com`; "Request approval" emailed the reviewers through the sink; nothing approved or released. **Not run in a real Slack workspace.**
- Exports (I10): the evidence pack opens, has an index entry for every file, every SHA-256 in the manifest matches, approvals carry the reviewer's evidence and the version digest, and `audit.csv` equals the dashboard export. Decision logs: JSON lines resume after a restart without duplicates; OTLP/HTTP JSON was received by a local stand-in collector (stdlib HTTP server), a 503 left the cursor in place and the next export delivered everything. **Not run against a real OpenTelemetry collector** (none installed).
- Client recipes (I11): the Python `mcp` SDK recipe ran against a real uvicorn instance on 127.0.0.1:3162 (confidential document `WAITING_POLICY` / `TRAINING_ALLOWED` after the terms changed; public document `DELIVERED`; wrong token refused) and in pytest. Claude Code 2.1.303: `claude mcp list` showed `✔ Connected` with an actor token and `HTTP 401` with a wrong one (entries removed afterwards); a full `claude -p` agent run failed to start because the CLI's sign-in had expired, so it is **not verified**. Claude Desktop, Cursor, LangChain and OpenAI Agents SDK configs are written but **not verified**.

## Frontend lane: e2e suite, monitor health, integrations page, accessibility and layouts (1 December 2026)

Branch `claude/swarm-frontend-277b06`, from `ac83da8`. macOS, Postgres 17 at 127.0.0.1:25439 (no Docker). The live demo stack was not touched.

- `pytest -q` (with `TEST_DATABASE_URL` pointing at a dedicated `privora_test_frontend` database): **696 passed** (691 before; 5 new in `tests/test_monitor_health.py`: sign-in required, pending then OK, a failed read named with the grace left and then expired, never read and failing, a monitor that stopped reading).
- `npm --prefix frontend run lint` clean; `npm --prefix frontend run build` compiled with TypeScript (it also type-checks `frontend/e2e/`).
- `npm --prefix frontend run e2e` (`@playwright/test` 1.60.0, Chromium already cached on this Mac): **15 passed in 1.7 min**. The suite started its own stack on 3130–3132 with a throwaway `privora_e2e` database and role, and afterwards the database was gone and nothing listened on 3130–3132.
  - Demo flow (17 s): every Sandbox service approved at baseline → **Start Privora** → work delivered → on the Policy Sandbox site, sign in, add "We may use customer content to train and improve our AI models." to CodePilot, publish → held count rose (every held task CodePilot, confidential, `TRAINING_ALLOWED`) while other deliveries continued → opened the change from the overview card (headline "CodePilot may train its AI models on your content") → **Review and approve** with evidence → nothing held, every previously held task `DELIVERED` with reason `ADMIN_ATTESTED`.
  - Contrast (WCAG 1.4.3, measured in the page by compositing the backgrounds) on all nine sections and the command menu, light and dark: no failures after the fixes below. Before them: light `--ink-3` was 3.6–4.1:1 on its surfaces (labels, KPI captions, scene captions), dark `--ink-3` 4.4:1.
  - Keyboard: the command menu opens from its button with Enter and with Ctrl/⌘K, typing "monitor" + Enter navigates, Escape closes and returns focus; the skip link is the first Tab stop and moves focus to the main content; the focused control shows a 2 px solid outline.
  - Reduced motion (emulated) and the **Full motion** switch turned off each leave no running animation (`document.getAnimations()`), no cards in the gate scene, and titles shown whole.
  - Live board: a polite `role="status"` summary at most every 10 s; the row lists are no longer live regions (they changed several times a second). The legend's rolling numbers are no longer `aria-live` either.
  - Layouts: no horizontal scroll on any section at 375×812 (before: the shell grid was 389 px wide on every page) or 768×1024; at 1280×720 every text containing a figure in the overview is ≥ 14 px (before: 24 elements at 8.7–13 px, including the gate scene's per-service counts, which now grow as the scene scales down).
  - Monitor health with the site up: four rows, all healthy; **Read now** on CodePilot reads its terms. Outage: stopping the suite's policy site raised the overview banner naming CodePilot, DocMind, FinanceParse and SupportFlow **2.3 s** after the stop (check interval 2 s), "the site didn't answer", with the grace time left; the Monitor health page showed all four as "Read failing".
  - Integrations: against this branch's backend (no integrations API) the page says "Integrations aren't available on this server". Against a mocked API following the I12 contract: a webhook whose last delivery was HTTP 500 shows red with its error; **Send test event** posts `{"target": "n8n"}` and shows the result; the delivery log lists both deliveries; creating a token posts the name and scopes and shows the secret once with a working Copy button, and it is gone after closing; **Revoke** asks first, "Keep it" sends nothing, confirming sends `DELETE /api/tokens/tok_1`.
- After stacking the Monitor health rows on phones and tidying the integration cards (`809c185`): `npm --prefix frontend run e2e` **15 passed in 1.3 min** (banner again 2.3 s after the stop), lint clean, build compiled.
- A deliberately broken page (the change page's "Review and approve" button renamed) made the demo test fail with screenshots and a trace in `frontend/test-results/`; the change was reverted.
- Not run: the `e2e.yml` workflow on GitHub (manual-only until the dev dependency is approved, and nothing was pushed); the integrations page against the Integrations A lane's real endpoints (they live on another branch); screen readers (VoiceOver/NVDA) by hand; Windows (the suite stops processes by process group, which is POSIX-only).

## Engine lane: reader fixes found at integration (2 December 2026)

Requested by the integrating session after merging the Sandbox lane (`claude/swarm-sandbox-c1f71d`). The merge itself was refused by this session's permission check, so it was not done here; the fixes were made on `claude/swarm-engine-eec6bd` and checked against that branch's files read with `git show` / `git archive` (no branch changed).

- Fixed in `privora/claims.py`: a closed list of work done for the customer ("solely to build your indexes, answer your queries …") reads as no secondary use, while open or vague purposes ("including other related purposes", "our business purposes") stay unclear (this also closes an earlier gap where "solely to run your account, including other related purposes" read as no secondary use); "the region chosen when it is created" sets up a later "that region"; "including" or "such as" is a hedge on residency only when places follow it; an exception the customer controls ("except where a customer asks for a linguist located elsewhere") reads as the named region plus `CUSTOMER_SELECTED`, while an exception the provider decides stays unclear; a customer's option to delete sooner is not a retention period; "every such access is approved …" is an access control, not a new human-review claim; voice vocabulary (recordings, transcripts, audio, listen); "our use of your Content for training" is training; a third party that is only a noun modifier ("third-party products") or that sends data in ("we'll receive information from that company") is not sharing; "the Prohibited Use Policy" is a document's name, not a negation.
- TranslateX: read as `CUSTOMER_SELECTED,EU` (stays in the EU unless the customer asks otherwise), so its baseline was not reworded.
- New `tests/test_reader_fixes.py` (33): the exact baseline and ElevenLabs sentences, plus negative tests for vague or open wording and checks that real sharing, training and access are still caught.
- This branch: `pytest -q` **867 passed**; with `PRIVORA_PUBLIC_SUFFIX_LIST=1` **867 passed**; `python -m workspaces.sandbox.check_baselines` exit 0.
- Against an export of `claude/swarm-sandbox-c1f71d` with this `claims.py`: its `check_baselines` (rendered pages, rule from `workspaces/sandbox.toml`) exit 0, all nine baselines `ambiguous: 0` and meeting the rule. Its `tests/test_elevenlabs_terms.py`: the 7 strict xfails now XPASS (the reader reads them correctly) and the moderation case passes, so at merge those 7 cases move from `KNOWN_MISREADINGS`/`VOICE_VOCABULARY_GAPS` into `READINGS`. Its `test_every_baseline_meets_the_rule_with_no_unclear_wording` fails only because it asserts the word `MISSING` never appears while `check_baselines` prints every topic's state, including `opt_out` (no baseline states one, correctly) and SupportFlow's `secondary_use`; at merge, limit that assertion (or the printed states) to the topics the rule enforces.

## Engine lane: security review fixes (2 December 2026)

From an independent review of the merged branch.

- HIGH, fixed: three exclusions added the day before could turn a strict reading on the four original topics into no statement, for every workspace. `SHORTER_BY_CHOICE` now removes only the customer's option and reads the rest of the clause ("Backups … retained indefinitely, although you can request deletion sooner" is INDEFINITE again). The "their own content" exclusion now covers only a third party publishing its own material ("allow third parties to make their content available"); "We sell their data to data brokers" is SALE again. A third party named as a noun modifier ("third-party products") is set aside only when it isn't after "to", "with" or "by", so "disclosed to third-party platforms" is PARTNERS again. The tightened "party receives" rule was replaced by the original one minus matches where we or you are the subject, so "Third parties, such as advertisers, may receive your content" is PARTNERS again (this wider loss was found while checking). "Every such access …" is set aside only when it adds no purpose of its own.
- Checked systematically: 1,067 sentences and texts (every string over 25 characters in `tests/`, the nine Sandbox baselines, the ElevenLabs file) read by `privora/claims.py` at `ac83da8` and at this commit, four original topics only. The only readings less strict than at `ac83da8` are the three ElevenLabs sentences that share nothing (collection, a login, links to third-party products), which the Sandbox lane recorded as misreadings; everything else is the same or stricter.
- LOW, fixed: a reviewer's approval now carries forward when a rule version has added or dropped an extended topic and the terms change only in wording (`same_meaning` re-fingerprints the approved version's readings under the current topics); a change on a newly enforced topic still waits for a reviewer.
- Tests added: `test_exclusions_never_loosen_the_original_topics` (10 sentences pinned to their strict readings, including the review's three) and `test_reviewer_approval_carries_forward_across_a_rule_that_adds_or_drops_a_topic`.
- `pytest -q` **878 passed**; with `PRIVORA_PUBLIC_SUFFIX_LIST=1` **878 passed**; `python -m workspaces.sandbox.check_baselines` exit 0. Against an export of `claude/swarm-sandbox-c1f71d` with this `claims.py`: its `check_baselines` exit 0 with all nine baselines `ambiguous: 0`; its ElevenLabs file has the same 7 strict-xfail cases now reading correctly (move them to `READINGS` at merge).

## Policy Sandbox: passcode limits per visitor behind a proxy (2 December 2026)

A security review of the policy-site changes found that wrong passcodes were counted per connecting address, which on Render is the proxy for everyone, with one counter shared by sign-in and both reset endpoints: ten wrong guesses from anyone locked every judge out of sign-in and reset for ten minutes. The editor cookie also lacked the Secure flag behind the proxy, where the site itself sees plain HTTP.

- Fix: counters are per visitor and per purpose (`login`, `reset`). With `POLICY_SITE_BEHIND_PROXY=1` (now set in `render.yaml`) the visitor is the `X-Forwarded-For` entry the proxy appended (`POLICY_SITE_PROXY_HOPS` from the right, default 1); forged left-most entries are ignored, and without proxy mode the header is ignored entirely. Tracking is capped at 10,000 visitors. The cookie is Secure on HTTPS, in proxy mode, or when `POLICY_SITE_PUBLIC_URL` is https.
- `pytest -q`: **1222 passed, 8 xfailed**. New tests: one visitor's failures don't lock out another behind the proxy; a forged left-most entry doesn't reset the attacker's counter; reset and sign-in counters are independent; forwarded addresses are ignored without proxy mode; hop counting and malformed headers; bounded tracking; the Secure flag behind the proxy, with a public https address, and not on plain local HTTP. `check_baselines` clean.
- Not verified on Render itself: that one hop is right for Render's edge (if another proxy sits in front, set `POLICY_SITE_PROXY_HOPS` accordingly).

## Ops lane: launcher audit, keep-awake, soak test, docs, Brownie (1 December 2026)

Branch `claude/swarm-ops-docs-1ce5b2`, from `ac83da8`, on macOS (no Docker). Everything below was run on a copy of the stack on ports 3140–3149 against a throwaway PostgreSQL 17 cluster on port 3149 (`initdb`, trust auth); the live demo stack (3000/8001/8002/8450, Postgres 25439) was not stopped, restarted or provisioned against.

- **Tests.** `pytest -q` with `TEST_DATABASE_URL` pointing at the throwaway cluster: **721 passed** (691 before this branch; new: `tests/test_ops_scripts.py` 18, including a real provisioning run without Docker; `tests/test_soak_checks.py` 11, which show that each soak check catches the failure it names; one Brownie regression test). `pytest -q tools/whackiest/tests`: 37 passed. `python -m workspaces.sandbox.check_baselines`: exit 0. The frontend was not changed, so lint and build were not re-run.
- **Start and stop scripts (O1).** Every case and result is in `docs/EDGE_CASES.md`, "Area 8". Briefly: Docker missing or not running, start twice in a row and at the same time, a port in use, another checkout's Privora on our port, a stale PID file, and `--no-docker` from a folder whose path contains spaces were all run. Before the fix, `./stop.sh` from any copy would have stopped the live demo. Windows was **reviewed by reading only**.
- **Keep-awake workflow (D1).** The ping step of `.github/workflows/keep-policy-site-awake.yml`, extracted and run with bash against the copy's local site (trusting its certificate through `CURL_CA_BUNDLE`): HTTP 200 → exit 0 and a step summary. Refused port → exit 1 with the fallback message. `http://…` and an address with a path → exit 1 with the reason. **Not run on GitHub** (the branch isn't pushed, and no `POLICY_SITE_URL` variable or Render service is set up from here). So "answers in under 2 s after 30 minutes idle" is not verified, and edits surviving a redeploy is the Sandbox lane's half.
- **30-second fallback (D1).** With `POLICY_SITE_URL` pointing at an unreachable host, the Sandbox showed `FETCH_FAILED` and kept its approvals. Commenting the line out and re-running with `PRIVORA_POLICY_SITE_LAN=1 --sandbox-only` took 9 s; all four terms read `OK` from the local site within 15 s, and the site answered on the machine's Wi-Fi address.
- **Click-through for the runbook and Q&A (D5).** In the built-in browser against the copy: the Production overview with **Add a website**. Via the API: `mistral.ai` tracked its DPA, and `zoom.us` returned `NEEDS_CHOICE`. Anthropic API's service page with the blast radius and "Could be sent next" (3 documents). The Sandbox's **Start Privora**. A FinanceParse "365 days" edit published through the copy's policy site, which held Priya's invoices; the Policy changes page showed the before/after, the decision trace and the blast radius of version 1. **Review queue** listed 3 held. Revert → `POLICY_APPROVAL_CARRIED_FORWARD`, 0 held 10 s later. **Privacy Autopilot** labelled "Preview: not enforcing live traffic". The Remove button on an added provider. Over MCP (`claude-code` token): six tools, five `readOnlyHint`; `check_transfer` returned `WOULD_WAIT`/`MISSING_RETENTION` for the three confidential documents and `WOULD_SEND` for the two public ones.
- **Brownie (B1).** No Anthropic key exists, so the Claude path was not run; `CONTRIBUTING.md` lists what to run once a key and the `ANTHROPIC_API_KEY` secret exist. Rules path on ten real commits of this repository (each re-staged in a throwaway clone, `suggest --json --no-ai`, system Python 3.9):

  | Commit (as written) | Rules suggested |
  | --- | --- |
  | `checkpoint: cover code reading, scoping and doc summaries` | `checkpoint: update tests for whackiest` |
  | `Mark each finding's category with a dot instead of a thick side border` | `polish: improve globals ui` |
  | `Stop the delivered card short of the destination box` | `polish: improve autopilot ui` |
  | `Record Privacy Autopilot phase 1: the decision and what was verified` | `scribble: update architecture decisions and verification` |
  | `Add the Privacy Autopilot engine and a read-only preview API` | `whack: add sanitize and app` (also: checkpoint; split suggested) |
  | `Add the Privacy Autopilot page to the dashboard` | `polish: improve frontend ui` |
  | `Accept text files up to 200,000 characters and keep large scans fast` | `checkpoint: update tests for sanitize and workspace` (a person would say `tune`) |
  | `unbreak: read what the code does instead of listing names in the README` | `whack: add codemap and whackiest` |
  | `unbreak: scope start/stop to this checkout, add --no-docker and ports` | `whack: add scripts` (also: unbreak) |
  | `whack: keep the public policy site awake, add a LAN fallback` | `blueprint: add keep policy site awake` |

  The prefixes are defensible in 8 of 10. The descriptions name files rather than intent, which is the rules' known limit and what the Claude path is for; `CONTRIBUTING.md` tells people to rewrite them. Installed hooks in a throwaway clone: `-m "note edge cases"` became `scribble: note edge cases`, and `-m "feat: x"` became `scribble: x` (no terminal). **Bug found and fixed:** after this branch added a CI workflow, `readme --check` reported the README out of date although regenerating changed only the fingerprint comment, so the Action would have opened a pull request with no visible change. A block that differs only in its fingerprint now counts as unchanged (`tools/whackiest/whackiest/readme.py`, with a test).
- **Load and restart soak test (T1).** `python -m scripts.soak_test` (`--admin-url` = the throwaway cluster; own policy site on :3145, own instance on :3146, workspace `soak`). Three runs in a row, all **PASSED**:

  | Run | Settings | Tasks (per minute) | Policy changes | SIGKILL restarts | Result |
  | --- | --- | --- | --- | --- | --- |
  | 1 | 25 min, 120/min, a change every 120 s | 2,978 (120) | 12 break/revert cycles across all four services and all four kinds (training, retention, sharing, unclear) | 2, both while work was held; neither landed mid-delivery | all 2,978 delivered with exactly one receipt each; 253 tasks were held at some point and every one was released; each revert released held work within 1–4 s |
  | 2 | 15 min, 120/min, every 90 s, crashes aimed at a delivery in flight | 1,765 (118) | 9 cycles | 2, each with 1 task `RUNNING` | all 1,765 delivered: the two in-flight deliveries had written their receipts, so recovery settled them as delivered; 136 held and released, 3–4 s after each revert |
  | 3 | as run 2 | 1,767 (119) | 9 cycles | 2, each with 1 task `RUNNING` | 1,765 delivered; the two in-flight tasks became `INTERRUPTED / DELIVERY_OUTCOME_UNKNOWN`, had no receipt and were never sent again; 131 held and released, 1–4 s after each revert |

  Each run checked, from the database: at most one DELIVERED event per task; every delivered task has its receipt and no receipt exists for an undelivered task; no event after INTERRUPTED; no task left QUEUED or RUNNING; every task final or held with a reason; nothing held after the last revert; no FAILED task; throughput at least half the requested rate. Held work survived each restart (still held after it) and was released by the revert. Not covered: a crash of the policy site or the database, more than one worker, and rates above 120/min (the dashboard's maximum is 240). Reports: `soak-report.md` / `.json` in each run's work folder.

## Combined swarm branch (2 December 2026)

Branch `swarm/integration`: `fix/readme-generator` plus all six lanes (`claude/swarm-engine-*`, `-sandbox-*`, `-frontend-*`, `-ops-docs-*`, `-integrations-a-*`, `-integrations-b-*`), merged one at a time with the checks below after each merge.

- **Cross-lane problems found only by merging, and fixed here:** Integrations A's `privora/integrations.py` and B's `privora/integrations/` package shared a name (Python imports the package, so `/api/integrations`, tokens and notices would have vanished; A's module is now `privora/automation.py`); both lanes stored their object in `app.state.integrations` (B's is now `app.state.outbound`); a shim test re-imported `privora.events` and declared its model twice; the new residency and secondary-use readers marked four new Sandbox baselines unclear (fixed in the engine lane); three e2e checks assumed four Sandbox services (there are nine).
- **Independent security review of the combined diff** (a separate reviewer, read-only): 6 findings, all fixed. High: the reader read the original four topics more leniently for every workspace (engine `90a7276`). Medium: the IMAP poller didn't verify certificates; Slack, voice and email read a different event shape from the hub's (Slack never posted, alerts spoke a Python dict); anyone could lock judges out of the policy site's login (sandbox `3bc5617`). Low: notice previews could reach hosts outside `LIVE_POLICY_HOSTS`, now refused and labelled unverified; reviewer approvals stopped carrying forward after a rule changed its extended topics (engine `90a7276`). Also: the API docs (`/docs`, `/redoc`, `/openapi.json`) are now off unless `LIVE_API_DOCS=on`.
- **Final run, on a quiet test database:** `pytest -q` **1535 passed**, no expected failures; `python -m workspaces.sandbox.check_baselines` exit 0, all nine baselines `ambiguous: 0`; `npm --prefix frontend run lint` clean; `npm --prefix frontend run build` compiled; `npm --prefix frontend run e2e` **15 passed** (the full judge demo in Chromium against a throwaway stack, every page, the Integrations page against the real API, the outage banner 2.3 s after the policy site stopped); `npm audit --omit=dev` 0 vulnerabilities; a single Alembic head.
- **Unauthenticated probe:** every route in the OpenAPI schema called with no session and no token: only `/api/health` answers; Slack actions and the voice-agent tools answer 404 while switched off; everything else 401.
- **Wiring tests with the real hub on:** a real policy change sends the review email, posts to Slack and speaks a correct sentence; with the hub off nothing is sent.
- **Soak test** (ops lane): three runs, about 6,500 tasks at about 120/min, 30 break/revert cycles, 6 SIGKILL restarts (4 aimed at deliveries in flight): no duplicate deliveries; in-flight tasks without a receipt became `INTERRUPTED` and were never resent; all held work released 1–4 s after each revert.
- **Not exercised:** real n8n, ElevenLabs, SMTP, Slack, IMAP or Anthropic accounts (all tested against local stand-ins or mocks); the GitHub Actions workflows on GitHub; Windows start scripts; the policy site behind Render's proxy. Features marked "Proposed, awaiting approval" in `docs/ARCHITECTURE_DECISIONS.md` are built and tested but off by default.
- **Policy site behind a Render-style proxy** (`scripts/checks/render_proxy_check.py`): the site started with `render.yaml`'s own start command and environment (`POLICY_SITE_BEHIND_PROXY=1`), requests sent the way Render forwards them (the client's address appended to `X-Forwarded-For`, `X-Forwarded-Proto: https`). Passed: an attacker guessing passcodes is locked out even while spoofing the judge's address on the left; the judge still signs in and gets a `Secure` cookie; reset still works; a different spoofed address doesn't unlock the attacker. Assumed, not confirmed on Render itself: one proxy hop (`POLICY_SITE_PROXY_HOPS`, default 1). Windows `start.cmd` / `scripts/start.ps1` remain unrun (no Windows machine; installing PowerShell here needs an administrator password).

## 2026-12-02 · CI hang in the event hub's drain (PR #5)

- **Symptom:** on GitHub Actions, `uv run pytest -q` froze at about 65–75% in 3 of 4 runs and was cancelled after 24 minutes. Reproduced locally in 3 of 5 full runs.
- **Diagnosis:** `faulthandler` and a thread-side dump of the hub showed `EventHub.drain` at 100% CPU, with one *finished* task still in `inflight`.
  - `asyncio.gather` over tasks that are all finished returns a completed future, and awaiting it never yields to the event loop.
  - So the task's own discard callback never got its turn, and `drain` re-gathered it forever.
  - The same pattern was in `HoldAlerts.drain` (`privora/alerts.py`) and `SlackNotifier.drain` (`privora/integrations/slack.py`).
- **Fix:** each drain forgets finished tasks before gathering the rest.
- **Regression test:** `tests/test_events.py::test_drain_returns_when_a_finished_delivery_was_never_forgotten`. Without the fix it hangs; with the fix it passes.
- **Run after the fix:** full suite three times in a row, 1536 passed each time (about 1m46s per run), with no `faulthandler` timeouts.
- **Follow-up on the first CI run after the fix:** the hang was gone (1535 of 1536 passed in about 2m26s on both runs), but `test_integrations_clients.py::test_python_recipe_submits_and_is_held_when_the_terms_change` saw `RUNNING` where it expected `DELIVERED`.
  - The sample agent was given `wait_seconds=1` to see its task settle, and the slower runner needed longer.
  - The test now allows 20 seconds. The recipe stops polling as soon as the task settles, so the test still takes about 2 seconds locally.

## 2026-12-02 · Switching on the thirteen approved features

Run on branch `feat/switch-on-approved-features`. Every new default is listed in docs/ARCHITECTURE_DECISIONS.md, under "The thirteen proposed features · Approved 2026-12-02".

- **`pytest -q` (full suite):** 1537 passed.
  - Tests that cover the plain policy-site editor now set `POLICY_SITE_JUDGE_SESSIONS=0` explicitly.
  - New `test_judge_sessions_are_on_by_default`: the unset variable means judge sessions are on, and a publish without a base revision gets 409.
  - The suffix-list test now treats the unset variable as "list on" and `0` as the stopgap.
- **`python -m workspaces.sandbox.check_baselines`:** `ambiguous: 0` for every service.
- **`npm --prefix frontend run e2e`:** 15 passed. The suite provisions its own workspace, so it ran with `LIVE_EVENT_HUB`, `LIVE_AUTOMATION_TOKENS` and `LIVE_NOTICES` on. Its policy site ran with judge sessions on (the default), and the demo spec published through the real form, which sends `base`.
  - The first attempt failed the dashboard type check because of stale generated types in this checkout's `frontend/.next/types`, left over from an older UI. That's a git-ignored build output, so I deleted it.
- **Not run:** anything that needs a real Anthropic, Slack, ElevenLabs, SMTP, IMAP or n8n account. Those features are on, but do nothing until their keys are set.
- **First CI run of `e2e.yml` on a pull request:** it failed at `npx playwright install --with-deps chromium` with "Playwright does not support chromium on ubuntu26.04-x64", because `ubuntu-latest` is now Ubuntu 26.04. The job is now pinned to `ubuntu-24.04`.
- **Second e2e CI run (Ubuntu 24.04):** `playwright install --with-deps` hung for 18 minutes in `apt-get update` against the Azure Ubuntu mirror, so I cancelled it. The step now installs only the browser, since the runner image already ships Chrome's libraries, and has a 10-minute limit.

## 2026-12-02 · Keeping work moving, transition plans, calendar feed

Run on branch `feat/continuity-transitions-calendar`.

- **`pytest -q`:** 1568 passed, run twice.
  - **`tests/test_continuity.py` (18 tests):** business hours and time zones; overnight expiry kept until the next opening; hold limits that escalate, cancel or send a redacted copy; the redacted copy refused for a credential and when the rule forbids public data; `work.overdue` and `work.briefing` reaching the event hub; the `/api/continuity` report.
  - **`tests/test_planning.py` (13 tests):** plans before and after a change, and when the new terms couldn't be read; deletion requests drafted from receipts (checked to hold no document content) and their status moves; the API; the calendar's JSON and `.ics` output, RFC 5545 folding, and the subscription key (404 without it or with a wrong one); retroactive-wording quotes; calendar-token validation.
- **`python -m workspaces.sandbox.check_baselines`:** `ambiguous: 0` for all nine services. The Sandbox file now sets business hours, two hold limits and privacy contacts.
- **`npm --prefix frontend run lint` and `build`:** clean.
- **`npm --prefix frontend run e2e`:** 15 passed. The suite's section list includes the new "Upcoming changes" page, so it is covered by the WCAG contrast checks (light and dark) and the 375 px and 768 px layout checks.
- **Not run:** real email, Slack or ElevenLabs delivery of the new events (stand-ins only); a calendar app subscribing to the feed; the redacted fallback with real documents (it is off in every workspace).

## 2026-12-02: Gemini for reading suggestions

- **Live call to `gemini-3.8-flash`:** with sample terms that had two unclear topics, it returned `OK` with 2 suggestions (training `OPT_OUT`, retention `INDEFINITE`). Both quotes passed `verify()`, and none were discarded.
  - `gemini-2.5-flash` was rejected first with "no longer available to new users".
- **Running Sandbox (8002):** restarted with `GEMINI_API_KEY` set. `GET /api/services/<id>/suggestions` reported `provider: gemini, available: true` for codepilot, financeparse, supportflow and docmind.
- **`pytest tests/`:** 48 failed. The same 48 fail with this change stashed, so they come before it. Most are a `ListError` saying the vendored Public Suffix List doesn't match its manifest, likely line endings in this Windows checkout. Everything else passed.
- **Not run:**
  - Frontend lint and build, because no frontend code changed.
  - `ruff`, because it isn't installed in the venv.

## 2026-12-02: Brownie Challenge 3, observability dashboard

Run on branch `claude/brownie-observability-38aeae`, branched from `master` at `fddb5d4`, on macOS with local PostgreSQL on port 25439.

- **`pytest tests/test_observability.py`:** 8 passed. The tests drive real requests through the app (sign-in, overview, a missing task, an unknown path, MCP without a credential, a real MCP tool call with an actor token, a route that raises) and check:
  - exact request counts;
  - 4xx and 5xx counts and rates;
  - average and P95 latency;
  - route templates instead of raw IDs;
  - active clients by kind;
  - that this page's own polling is excluded;
  - that no admin secret, cookie or token appears in the response or in the stored state.
  
  The unit tests at the end use a fake clock to check minute buckets, the nearest-rank P95, active-client expiry after 5 minutes, and the latency-sample caps.
- **`pytest -q` (full suite, `TEST_DATABASE_URL` on the local PostgreSQL):** 1545 passed.
- **`npm --prefix frontend run lint`:** clean. **`npx tsc --noEmit`:** clean. **`npm --prefix frontend run build`:** compiled.
- **`npm --prefix frontend run e2e`:** 16 passed.
  - The new test opens Observability, requests a missing task through the Next proxy, and waits until the failed-request tile goes up. It then checks that the log shows `GET /api/tasks/{task_id}` without the raw ID.
  - Observability is in the page list, so the WCAG contrast checks (light and dark) and the 375 px and 768 px layout checks also cover it.
  - The final run also included a temporary screenshot spec (17 passed in total), which I deleted afterwards. I looked at the screenshots at 1440 px (light and dark) and 375 px.
- **Not run:** the page against the long-running local stack on :3000, and screen readers by hand.
- **First CI run of `e2e.yml` on PR #9:** 2 failed, 13 passed.
  - "calm motion…" timed out: with the tenth nav link, the rail's footer (the Full motion switch) ended up below the 1280×720 window with Linux fonts. It fit with macOS fonts, which is why the local run passed. The rail now uses tighter spacing on screens up to 820 px tall and scrolls when it still doesn't fit.
  - "reduced motion…" saw a KPI bump animation (shortened to 0.01 ms) still running at the instant it checked. That's on the Overview, which this branch doesn't change.
  - After the fix, `npm --prefix frontend run e2e` locally: 16 passed.
- **Second CI run (`127bd9b`):** the rail fix worked, and the Full motion click went through. "calm motion…" then failed on 21 animations caught running on the Overview: row-in, stamp, door ring, bar drop and the KPI bump. Calm motion shortens these to 0.01 ms, and the snapshot landed in the same frame as a live decision from the running workload.
  - `runningAnimations` in `frontend/e2e/audit.ts` now ignores animations whose active duration is 1 ms or less. Infinite and real-length animations still fail the check.
  - Local `npm --prefix frontend run e2e` afterwards: 16 passed.

## 2026-12-02 · Showing every feature on the dashboard

Run on branch `feat/visualize-features`.

- **Backend:** held tasks carry `hold` (start time, hold limit, action, deadline, overdue); the overview reports `rerouted_24h`; `GET /api/agents/recent` lists who called which MCP tools in the last 5 minutes (in memory; names and tool names only, never arguments). Covered by `tests/test_visualize.py` (4 tests).
- **`pytest -q`:** 1609 passed.
- **Frontend:**
  - a hold countdown on held tasks (Review, Activity, task drawer);
  - an office-hours chip in the top bar;
  - "CodePilot → DocMind · moved to backup" on rerouted tasks, plus a "Moved to a backup" tile on the Overview;
  - a "More topics" table on each service;
  - an "Agents connected through MCP" panel on the Overview;
  - a "Vendor emails received" list on Upcoming changes.
- **`npm run lint` and `build`:** clean.
- **`npm run e2e`:** 16 passed (WCAG contrast in both themes, 375 px and 768 px layouts, the 14 px projector check). The first run flagged the new chip at 13 px; it is now 14 px.
- **Not covered by e2e:** a held task with a hold limit, and the vendor-email list with real rows.

## 2026-12-02 · A backup code reviewer and a Fallbacks view

Run on branch `feat/fallbacks`.

- **ReviewLoop:** a new fictional code-review service with terms that meet the rule (`policy_site/baselines/reviewloop.md`, which reads cleanly in `check_baselines`). It's listed as `alternatives` for `riya-code-review` and `dev-sdk-review`.
- **`GET /api/fallbacks`:** each workflow's own provider, then its backups, each decided by the engine now (read-only); which one gets work right now; and what moved in the last day.
- **Dashboard:** a "Fallbacks" section showing each route as a flow with the active path lit, plus an Overview card while a fallback is active.
- **`scripts/demo_fire.py break|fix <provider>`:** demo cues that edit the local Policy Sandbox site.
- **`pytest -q`:** 1707 passed. New: `tests/test_sandbox_services.py::test_codepilot_held_work_moves_to_reviewloop`, which uses the real Sandbox file and site, and `tests/test_visualize.py::test_fallback_routes_show_where_work_goes_now`, which covers the primary, backup and waiting states. Tests that counted nine services now count from the registry.
- **`npm run lint` and `build`:** clean.
- **`npm run e2e`:** 16 passed. `demo.spec.ts` now tells the fallback story:
  1. the judge edits CodePilot, and work is delivered by ReviewLoop marked as moved from CodePilot;
  2. the judge breaks ReviewLoop too, and confidential work is held;
  3. CodePilot is approved with evidence, and all held work is delivered.
- **Not run:** `demo_fire.py break|fix` against the live demo stack. Its sign-in and editor parsing were checked only by reading the code.
