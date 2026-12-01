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

## Engine lane: F2, F1, C1, E1 (1 December 2026)

Branch `claude/swarm-engine-eec6bd`, from `ac83da8`. All four items are proposed and off by default (see their records in `docs/ARCHITECTURE_DECISIONS.md`). Run on macOS against Homebrew PostgreSQL 17 (`TEST_DATABASE_URL` pointing at a dedicated `privora_test_engine` database), Python 3.12 from `uv sync --locked`.

- Baseline before any change: `pytest -q` **691 passed**.
- After all four: `pytest -q` **834 passed**; the same with `PRIVORA_PUBLIC_SUFFIX_LIST=1` (E1 on) **834 passed**, so every EDGE-21 test passes through the Public Suffix List too. Existing claims tests (`test_claims.py`, `test_edge_claims.py`, `test_adversarial_policies.py`, `test_policy_site.py`) pass unchanged.
- New tests: `tests/test_extended_dimensions.py` 82 (F2: positive, negative and unclear sentences per topic, fingerprints unchanged when not enforced, holds and releases on residency, dashboard rule, backfill of older versions, a withdrawal surviving a rule change, checked to fail without the fix); `tests/test_reroute.py` 16 (F1: only to a listed alternative the engine allows now, never unlisted, stale or unapproved, never public work, never after a receipt or for interrupted work, capped, two restarts with no duplicate task, event or receipt); `tests/test_reading_suggestions.py` 21 (C1: invented quotes discarded, nothing that decides imports the module, held work stays held, label shown, off without switch or key; the Anthropic client is mocked); `tests/test_public_suffix.py` 24 (E1: gitbook tenants separate through the list, wildcard, exception and IDN rules, tampered copy refused, update script `--check`).
- `python -m workspaces.sandbox.check_baselines` (now finds the baselines relative to the repository): all four baselines `ambiguous: 0` across all eight topics, and they still meet the Sandbox rule.
- `python scripts/update_public_suffix_list.py --check`: OK, version `2026-11-30_18-44-25_UTC`, commit `38e0f384d199`. The list was downloaded once from https://publicsuffix.org/list/public_suffix_list.dat; the update path itself (download and rewrite) was not re-run.
- Not run: no real Anthropic API call (no key; the `anthropic` package was not installed because a new dependency needs approval). `frontend/` was not touched, so lint and build were not re-run. No live servers were started.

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
