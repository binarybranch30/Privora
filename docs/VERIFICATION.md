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
