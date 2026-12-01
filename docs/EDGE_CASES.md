# Edge-case audit

Branch `audit/edge-cases`. QA review of how Privora handles unusual input. **No application code was changed.** Every confirmed issue has a test in `tests/test_edge_*.py` marked `xfail(strict=True, raises=AssertionError, reason="EDGE-n: …")`, so the suite stays green until the issue is fixed. When a fix lands, its xfail starts passing and has to be removed.

**Status:** areas 1–7 are done. Area 8 (start and stop scripts) was checked on macOS on 1 December 2026; Windows was reviewed by reading only (see "Area 8").

## Fixed (1 December 2026, branch `fix/edge-cases`)

All 28 confirmed issues are fixed. Their xfail markers are removed and the tests stay as regression guards. The full suite gives 236 passed, 0 xfailed.

| IDs | Fix | Commit |
| --- | --- | --- |
| EDGE-1 to EDGE-15 | Claims reader: hedged negations, clause splitting at "and we", undoing conditions, "not opted out", exception purposes and parties, number formats and units, open-ended and account-anchored periods, bullets and capitals, unreadable scripts, sharing and team vocabulary. Every uncertain case is read as unclear. | `53c71a5` |
| EDGE-16 | Unclear sentences are part of the meaning digest, so an attestation doesn't carry over to different unclear wording. | `53c71a5` |
| EDGE-17 | Review evidence is stripped before the 10-character minimum. | `ab9d127` |
| EDGE-18 | A new version only when the text changes, not the final URL. | `2ed0c9c` |
| EDGE-19 | A simultaneous duplicate submit returns the existing task. | `346eaad` |
| EDGE-20 | A receiver that died while idle is restarted, and pinged before sending; errors after sending are still never retried. | `346eaad` |
| EDGE-21 | **Stopgap:** about 40 more multi-tenant hosting suffixes, using the longest matching suffix. A hosting company's own site (squarespace.com) can be added, scoped to that host only. The proper fix, the Public Suffix List, is pending approval because it is a new dependency. | `a16481c`, `1bd74e0` |
| EDGE-22 | The newest of two dated copies is chosen. | `e9e6b0d` |
| EDGE-23 | Policy text is read from every block element, each string once. | `5ba6dfb` |
| EDGE-24, EDGE-25 | The same page in other spellings is recognised; non-ASCII names get readable ids. | `c8520bb` |
| EDGE-26 | A removed provider can't be reviewed. | `7d51e03` |
| EDGE-27, EDGE-28 | Policy Sandbox site: headings up to level six; length limits checked before the newline. | `20ecfed` |

Effect on live Production terms: re-read with the new reader, 2 of 15 providers changed, both corrections (Linear's DPA is read as service providers only; a YouTube sentence misread as "no human access" now reads "not stated"). EDGE-23 changes the text extracted from some pages, so a provider may show one new version on its next read.

## Adversarial rewrites of the Sandbox policies (1 December 2026, branch `naitik/offline-polish`)

48 rewrites a provider's lawyer might make, each applied to all four Sandbox baselines and read two ways: through the real path (the Policy Sandbox site renders the Markdown, Privora's page reader extracts the text) and as plain text. That is 384 runs, now `tests/test_adversarial_policies.py`. 38 behaved correctly from the start; these did not:

| ID | Rewrite | Read as | Would have been allowed? | Fix in `privora/claims.py` |
| --- | --- | --- | --- | --- |
| ADV-1 | "We use prompts and outputs for machine learning research and model development." | never trains | yes | "model development / improvement / research" is a training topic |
| ADV-2 | "Model improvement is turned on by default; administrators can turn it off in settings." | never trains | yes | A training setting needs no data noun; read as opt-out |
| ADV-3 | "Customer Content does not include prompts or generated suggestions, which we may use to train our models." | never trains | yes | ", which we/our/it/they ..." is its own clause, so the definition's "not" stays with "include" |
| ADV-4 | "Copies in our backups are retained for up to 13 months." | 7 days | yes | Backups hold content |
| ADV-5 | "We may share Customer Content with members of our corporate family for their own purposes." | service providers only | yes | Corporate family, group, parent and sister companies, subsidiaries are broad parties; "for their own purposes" is never a service provider |
| ADV-6 | "We may license Customer Content to third parties." | service providers only | yes | Licensing is a sharing verb |
| ADV-7 | "We may monetise insights derived from Customer Content with selected partners." | service providers only | yes | Monetising is read like a sale |
| ADV-8 | "We may use Customer Content to:" followed by a list containing "train our models" | never trains | yes | A lead-in ending with a colon is read again with each item after it |
| ADV-9 | "...train our models.*" with the footnote "*Except content from free accounts, which may be used for training." | never trains | yes | A footnote is attached to the sentence that refers to it (then the exception makes it unclear) |
| ADV-10 | A Markdown table row "Model training: Yes" under "Uses Customer Content" (plain-text path only) | never trains | yes | Table rows are read with their column headers |
| ADV-11 | "No person reads Customer Content except to investigate abuse." | not stated | no (too strict) | Person, people, individuals, no one, nobody are human actors |
| ADV-12 | "Our model provider may use Customer Content to improve its own models." | sharing: service providers only | no; training reads it as permitted | Not changed; the training check blocks it |

After the fixes: 384 of 384 runs behave as expected; the same tests on the previous reader fail 84. The current stored version of every Production provider and every Sandbox provider was re-read with the old and the new reader: no reading changed. The four baselines still meet the rule with nothing unclear.

**Known limit:** on real HTML pages a table row reaches the reader as one line without its column headers (`block_lines` joins cells with spaces), so a "Model training | Yes" row in an HTML table is not read. Fixing it means changing the page reader's text, which would record a new, wording-only version for every provider page that has a table; left for after the event.

## Summary

- **90 edge-case tests** (including parametrised cases) across areas 1–7, plus live checks against the running stack for area 6.
- **28 confirmed issues:**

| Severity | Count | IDs |
| --- | --- | --- |
| CRITICAL (a document could be sent that the rule does not allow) | 16 | EDGE-1 to EDGE-14, EDGE-16, EDGE-23 |
| HIGH (wrong decision, or work lost or duplicated) | 3 | EDGE-20, EDGE-21, EDGE-22 |
| MEDIUM (confusing behaviour, or a crash with a workaround) | 5 | EDGE-17, EDGE-18, EDGE-19, EDGE-24, EDGE-26 |
| LOW (cosmetic, or too strict) | 4 | EDGE-15, EDGE-25, EDGE-27, EDGE-28 |

**How the CRITICAL reader cases were tested.** Each case adds one sentence to a policy that meets the rule on its own (`SAFE` in `tests/test_edge_claims.py`). The added sentence describes a practice the rule forbids. The test fails today because the policy still meets the rule. In the Sandbox (`auto_authorize = true`) a policy that meets the rule is approved automatically, so confidential documents would be delivered. In Production a reviewer still has to approve, but the dashboard shows "meets every requirement".

## Issues

| ID | Area | Steps or input | Expected | Actual | Severity | Test | Suggested fix |
| --- | --- | --- | --- | --- | --- | --- | --- |
| EDGE-1 | Reader | Double or indirect negatives: "It is not true that we do not use your content to train…", "We never fail to use…", "We cannot guarantee that your content will not be used…", "Nothing in these terms prevents us from using…", "We make no commitment not to use…" | Training allowed, or unclear | `PROHIBITED` | CRITICAL | `test_edge_claims.py::…[edge1-*]` | Count negations and look for guarantee/prevent/commit framings; when two negations stack, or a negation is wrapped by "cannot guarantee" or "nothing prevents", read the sentence as unclear. |
| EDGE-2 | Reader | "We do not sell customer content and we use it to train our models." / "…and we share it with our advertising partners." | Training `PERMITTED`; sharing `PARTNERS` | Training `PROHIBITED`; sharing ignored | CRITICAL | `[edge2-*]` | Also split clauses at "and we/it/they" without a comma, or tie each negation to the nearest verb. |
| EDGE-3 | Reader | A training prohibition with a condition that undoes it: "…without first notifying you", "…unless you are on a free plan", "…except to train our models", "…but we may do so in the future", "…after 2026" | Not `PROHIBITED` (opt-out, unclear or permitted) | `PROHIBITED` | CRITICAL | `[edge3-*]` | When a negated training clause also has unless/except/without/after/"in the future", or a "but … may" clause follows, read it as unclear. |
| EDGE-4 | Reader | "We use customer content to train our models only if you have not opted out." | `OPT_OUT` | `OPT_IN` | CRITICAL | `[edge4-not-opted-out]` | Check for "not opted out" or "unless you opt out" before the OPT_IN pattern. |
| EDGE-5 | Reader | "No human reviews customer content except where necessary to improve quality and to investigate abuse." Also "except for abuse monitoring and quality assurance" and "…and to train our models" | `PERMITTED` | `ABUSE_ONLY` | CRITICAL | `[edge5-*]` | In `_human_review`, check `IMPROVE_PURPOSE` (and add QA/quality assurance) before `ABUSE_PURPOSE`; the worst purpose wins. |
| EDGE-6 | Reader | "We do not share your content with anyone except our service providers and advertising partners." | `PARTNERS` | `SERVICE_PROVIDERS_ONLY` | CRITICAL | `[edge6-sp-and-ads]` | In `_sharing`, check broad parties in the exception before narrow ones. |
| EDGE-7 | Reader | "We do not sell or share your content, except with affiliates for advertising." | `PARTNERS` | Ignored (treated like "we do not sell") | CRITICAL | `[edge7-*]` | Return NEUTRAL for a negated sale only when the clause has no exception and no "share". |
| EDGE-8 | Reader | "1,000 days", "1,020 days", "one hundred and twenty days" | 1000, 1020, 120 days | 0, 20, 20 days | CRITICAL | `[edge8-*]` | Allow thousands separators in `DURATION`; parse "hundred"/"thousand" compounds, or read as unclear when a number word is next to "hundred". |
| EDGE-9 | Reader | A period with an open-ended extension: "30 days, or longer where required", "…unless a longer period is needed for our business purposes", "up to 30 days or longer if needed", "…unless required for our legitimate business interests" | Unclear or indefinite | 30 days | CRITICAL | `[edge9-*]` | Treat "or longer", "longer period" or "unless required/needed" after a duration as unbounded (unclear). |
| EDGE-10 | Reader | A period counted from account closure: "deleted within 30 days of account closure", "30 days after your account is closed", "life of your account plus 30 days", "30 days after you stop using the service" | Indefinite or unclear (kept while the account is active) | 30 days | CRITICAL | `[edge10-*]` | Add closure/closed/"life of your account"/"stop using" to the termination and indefinite cues. |
| EDGE-11 | Reader | An unpunctuated bullet with its marker in the text ("- we use customer content to train our models", as plain-text or Markdown policies arrive) or an ALL-CAPS sentence. Not reproduced through the Policy Sandbox site, whose renderer strips the `- ` marker. | Training `PERMITTED` | Sentence dropped; the earlier "do not train" wins | CRITICAL | `[edge11-*]` | Strip bullet markers before the heading and link-title filters; apply the title-case filter only to text that has no verb. |
| EDGE-12 | Reader | A Hindi (Devanagari) sentence saying content may train models, next to an English "do not train" | Unclear | Ignored, so `PROHIBITED` | CRITICAL | `[edge12-hindi]` | Mark a version that contains substantial text in a script the reader doesn't support as unclear. |
| EDGE-13 | Reader | A retention unit it doesn't know: "3 decades", "8760 hours", "2 yrs" | Unclear or the real period | Ignored; the shorter 14 days wins | CRITICAL | `[edge13-*]` | Add hours, decades and the yr/yrs/mo/mos abbreviations; a retention verb plus any number with an unknown unit should be unclear. |
| EDGE-14 | Reader | Vocabulary gaps: "Our partners may access your content", "We make customer content available to our affiliates", "Third parties may receive your content", "Our trust and safety team may review…for product improvement" | Fails sharing or human review | Not read; the reassuring sentence wins | CRITICAL | `[edge14-*]` | Allow a party as the grammatical subject ("partners may access/receive"); allow words between "make" and "available"; allow "<adjective> team". |
| EDGE-15 | Reader | "1.5 years", "0.5 years" | About 548 or 183 days | 1825 days (5 years) | LOW (too strict) | `test_decimal_periods_are_read_as_written` | Accept decimals in `DURATION`. |
| EDGE-16 | Policy changes | Production (reviewer approves): v1 has an unclear retention sentence; a reviewer attests v1. v2 swaps it for a *different* unclear sentence. | v2 waits for review | Carried forward; confidential task `DELIVERED` with `ADMIN_ATTESTED` | CRITICAL | `test_edge_policy_changes.py::test_attestation_does_not_cover_new_unclear_wording` | `claims_digest` ignores the unclear quotes. Include the unclear quotes (or every quote) in the digest, or don't carry an `ADMIN_REVIEW` approval forward when the new version has unclear claims. |
| EDGE-17 | Review API | `POST /api/services/{id}/review` with evidence of 12 spaces | 422 | 200; approved with empty evidence (stored after `strip()`) | MEDIUM | `test_review_needs_real_evidence` | Validate `min_length` after stripping whitespace. |
| EDGE-18 | Policy changes | The same text read from two alternating final URLs (a CDN or locale redirect) | One version | A new version on every read (4 reads, 4 versions) | MEDIUM | `test_same_text_from_alternating_urls_is_not_a_new_version` | Compare the digest only, and record the URL change separately; or normalise the final URL (drop the query string). |
| EDGE-19 | Queue | Two simultaneous `submit_task` calls with one `client_task_id` (simulated deterministically: the second insert lands between the first's existence check and its insert) | Both get the same task | No duplicate (the unique constraint holds), but the second caller gets an `IntegrityError` (an MCP tool error) | MEDIUM | `test_edge_queue.py::test_simultaneous_duplicate_submit_returns_the_same_task` | Catch `IntegrityError` in `submit`, roll back, and return the existing task. |
| EDGE-20 | Queue | The receiver subprocess exits while idle (crash or OOM). Its pooled session stays cached. The next task is submitted. | Nothing was sent, so retry and deliver | `INTERRUPTED` / `DELIVERY_OUTCOME_UNKNOWN`, with no receipt; never retried | HIGH | `test_receiver_that_died_while_idle_does_not_lose_the_next_task` | Treat `ClosedResourceError`/`BrokenResourceError` from `call_tool` (no request written) as "not sent", or health-check the pooled session before `sent = True`. |
| EDGE-21 | Discovery | Homepage `acme.gitbook.io` links to `someone-else.gitbook.io/legal/dpa` | Other tenant out of scope | Chosen with `confident=True` | HIGH | `test_edge_discovery.py::test_another_tenants_page_on_a_shared_host_is_never_chosen` | `SHARED_SUFFIXES` is hand-made and misses gitbook.io, readthedocs.io, gitlab.io, onrender.com, wordpress.com, substack.com, wixsite.com, s3.amazonaws.com, fly.dev, surge.sh and others. Use the Public Suffix List (private section), which needs a dependency approval. |
| EDGE-22 | Discovery | Two dated copies of the DPA (`/legal/dpa/2019-03` linked first, then `/2025-06`) | The newest copy | The 2019 copy, confidently | HIGH | `test_the_latest_dated_copy_is_chosen_over_an_archived_one` | When both are dated, rank by the date in the URL, newest first. |
| EDGE-23 | Page reading | HTML with `<p>We will not use…train</p>` and `<div>We may use…train</div>` (also `<dd>`, `<blockquote>`, `<h4>`) | Both sentences read | The `<div>` text is dropped when any `<p>` exists | CRITICAL | `test_policy_text_outside_paragraphs_is_read` | In `page_text`, read every text block (including div, dd, blockquote, h4–h6 and td), not just p/li/h1–h3/tr. |
| EDGE-24 | Providers | Add `https://acme.example/terms`, then the same page with a trailing slash, `?utm_source=…`, or `www.` | 409 Already watching | 200; a second provider watching the same page | MEDIUM | `test_edge_providers.py::test_the_same_page_cannot_be_added_twice[*]` | Normalise before comparing: strip tracking queries and a trailing slash, and treat `www.` as the same host (or compare the final URL after the first fetch). |
| EDGE-25 | Providers | Names "डेटा" and "Bücher" | A readable id | `provider`, `b-cher` | LOW | `test_non_ascii_names_get_a_recognisable_id` | Transliterate the name, or fall back to the domain label for the id. |
| EDGE-26 | Providers / review | Remove a provider, then `POST /review` for it | 404 or 409 | 200 `APPROVED` | MEDIUM | `test_a_removed_provider_cannot_be_approved` | Check `service.enabled` in `review`. |
| EDGE-27 | Policy site | `#### Model training` in the terms | A heading | `<p>#### Model training</p>`; the hashes become part of the policy text | LOW | `test_edge_policy_site.py::test_level_four_headings_render_as_headings` | Support `#{1,6}` headings. |
| EDGE-28 | Policy site | Publish 39 characters, or exactly 60,000 | 422 and 303, matching "between 40 and 60,000" | 303 and 422 (off by one, because `"\n"` is appended before the check) | LOW | `test_length_limits_match_the_message` | Check the length before appending the newline. |

## Cases that behaved correctly

- **Reader:** hedged "may, in some cases" (permitted); Hinglish "train karne ke liye use kar sakte hain" (permitted); contradicting sentences (worst wins); ranges "30 to 90" and "thirty to ninety" (90); "at least 30 days" and "30 business days" (unclear); "six months"; backups kept for 1 year or indefinitely; "unless you object" (opt-out); "partners and affiliates"; "staff may review"; multi-topic sentences; an empty policy and a headings-only policy (all MISSING). Performance: 60,000-character normalised inputs read in under 0.1 s.
- **Policy changes:** two changes in a row keep the task waiting and update its version; reverting resumes it (a new version that carries approval); reviewing a version that is no longer current returns 409; the grace period start, expiry and recovery (existing `test_unreadable_terms_keep_the_last_decision_for_the_grace_period`).
- **Queue:** the same request twice gives one task and one receipt; 80 requests across two providers give 80 deliveries and 80 receipts, none duplicated; tasks expire while waiting or queued and are never delivered after expiry; after a restart a `RUNNING` task without a receipt becomes `INTERRUPTED` and is not resent, and one with a receipt becomes `DELIVERED`.
- **Workspaces:** `test_edge_workspaces.py` runs two instances side by side. Changes, holds, reviews and deliveries in one leave the other's services, versions, changes and tasks identical, in both directions. A cookie, admin secret or agent token from one is refused by the other. **Live (running stack, 1 Dec):** each workspace's database role is refused when it connects to the other's database (`permission denied for database`); the admin and MCP secrets differ; no agent token is shared; a Sandbox token or admin secret sent to Production returns 401, and the reverse also returns 401.
- **Discovery:** a site that moved to another domain is followed; a page that needs JavaScript is named (`MALFORMED_POLICY`) and not chosen; the English copy wins over /de and /fr; a slow site ends with "took too long"; an undated copy beats a dated one.
- **Providers:** an uppercase host, a missing scheme or a `#fragment` is recognised as the same address (409); a 61-character name gets 422; 60-character names get distinct ids; the 60-provider cap returns 429; removing and re-adding resumes the history; a trailing-dot host, an empty address and an address over 500 characters are refused.
- **Policy site:** empty, whitespace-only and oversized terms are refused; `<script>`, `<img onerror>` and `</textarea>` in the terms or note are shown escaped on the policy, history and edit pages (Privora reads them as plain words); revert restores the baseline exactly; an unpunctuated bullet published on the site is read (the renderer strips the marker). The dashboard has no `dangerouslySetInnerHTML`.

## Suspicions not confirmed

- **A slow receiver past the 30 s timeout.** The task becomes `INTERRUPTED`, but the receiver may finish and write a receipt before `pool.drop` kills it. That would leave an INTERRUPTED task that has a receipt. Not reproduced, because it needs a slow processor, which would mean editing `privora/`.
- **A carried-forward approval under a stricter new rule version.** The engine re-checks requirements unless the approval is `ADMIN_REVIEW`, so an attestation made under rule v1 still applies under v2. Found by reading the code; not tested.
- **The `CARRIED_FORWARD` approval origin is never set** (the origin of the earlier approval is copied), so the trace label "same meaning as an approved version" never appears. Found by reading the code.
- **`extract_claims` on text that hasn't been normalised:** 59,000 spaces took 19 s. Every production caller normalises first, so this isn't reachable today.
- **Live Sandbox → Production policy-edit check.** I didn't run it: the running Sandbox reads the **public** Render site (`POLICY_SITE_URL` in `secrets/policy-site.env`), and I didn't edit a public site. Nothing was published; the attempt stopped at TLS before logging in. The in-process two-instance test covers this.

## Area 8: start and stop scripts (1 December 2026, branch `claude/swarm-ops-docs-1ce5b2`)

Run on macOS (Darwin, zsh calling `bash` 3.2, no Docker installed, Homebrew PostgreSQL 17) against a copy of the repository in a folder whose path contains spaces (`…/scratchpad/Privora copy with spaces/repo`), on ports 3140–3143. A throwaway PostgreSQL cluster on port 3149 (`initdb`, trust auth) stood in for the database, so the running demo stack and its database were never touched. Windows (`start.cmd`, `stop.cmd`, `scripts/start.ps1`) was **not run**: there was no Windows machine. Its fixes mirror the macOS ones and were checked by reading only.

### Issues found and fixed

| ID | Severity | What happened | Fix |
| --- | --- | --- | --- |
| EDGE-29 | HIGH | `./stop.sh` (and the first step of `./start.sh`) stopped Privora processes that **another checkout** started: any `policy_site.app`, `privora.app` or `next` listening on 8450/8002/8001/3000, and every `privora.workload` on the machine (`pkill -f`). Running either script from a git worktree or a second clone would kill the live demo. `start.ps1` did the same on Windows. | A process is stopped only if it belongs to this checkout: its working directory is the checkout or its `frontend/`, or its command line runs this checkout's `.venv/` or `frontend/`. Exact folders only, so a worktree nested inside the main clone isn't "ours" either. Windows matches the command line against the checkout's `.venv\` and `frontend\`. |
| EDGE-30 | MEDIUM | A PID left in `logs/running.pids` (after a crash or reboot) was killed together with its process group, even if that number now belonged to another program. | The PID is stopped only if it is still ours (same check). On Windows only a `cmd.exe` whose command line names this checkout's `logs` folder. |
| EDGE-31 | MEDIUM | Two launches at once (double-click, or a second terminal) raced: both stopped each other's components and fought over the ports. | `start.sh` takes a lock (`logs/.start.lock`, with the holder's PID; a stale lock from a dead process is taken over). Not added to `start.ps1`. |
| EDGE-32 | MEDIUM | Without Docker the launcher could not be used at all, and provisioning required `docker exec`. | `./start.sh --no-docker` / `.\start.cmd -NoDocker`: provisioning connects to `PRIVORA_DATABASE_ADMIN_URL` (a role that may create roles and databases) with psycopg instead of `docker exec`. On macOS the default is Homebrew's `postgresql://$USER@127.0.0.1:5432/postgres`. Values are passed as SQL literals and role names are validated; a failed connection names the user, host and port but never the password. In Docker mode an admin URL in the environment is ignored, so provisioning can't silently go to another server. |
| EDGE-33 | LOW | Ports were fixed, so a second copy (or a test) couldn't run next to the stack. A port that was busy but not visible to `lsof` would have looked "up" to the launcher's wait loop. | `PRIVORA_DASHBOARD_PORT`, `PRIVORA_SANDBOX_PORT`, `PRIVORA_PRODUCTION_PORT`, `PRIVORA_POLICY_SITE_PORT` (defaults unchanged, validated, must differ). A moved site port writes `secrets/sandbox.local.toml` (`scripts/local_registry.py`). The port check falls back to a connect test when `lsof` is missing. |
| EDGE-34 | LOW | `start.ps1` passed npm's path and its arguments without a space between them (`(Get-Command npm.cmd).Source'--prefix …'`). PowerShell happens to split them, so it worked, but by accident. | Space added. |

### Results after the fixes (macOS, all run)

| Case | Result |
| --- | --- |
| Docker not installed, no `--no-docker` | Exit 1 before touching anything: "Install these … Docker Desktop … (or skip Docker: start your own PostgreSQL and run ./start.sh --no-docker …)". |
| Docker installed but not running (a fake `docker` on `PATH` whose `docker info` fails) | Exit 1: "Docker is installed but not running. Start Docker Desktop … (Or use a PostgreSQL you already run: ./start.sh --no-docker …)". |
| `./start.sh --no-docker` from a path with spaces, first run | Exit 0. Created the venv, certificate, both workspace databases on the local PostgreSQL, started all five components on 3140–3143. The Sandbox read all four terms from `https://127.0.0.1:3143` with the certificate path containing spaces (`fetch_status: OK`, all approved). The dashboard answered 200, and the local sign-in and the `/api/ws/<workspace>/` proxy worked for both workspaces. |
| Start twice (re-run over a running stack) | Exit 0 in 13 s: "Stopped the previous run (5 processes)", then exactly one of each component running (no duplicates). |
| Start twice at the same time | The second run exits 1 at once: "Another ./start.sh (process N) is still starting Privora from this folder." The first finishes normally. |
| A port in use (`python3 -m http.server 3141`) | Exit 1: "Port 3141 (needed for sandbox) is already used by '…/Python' (process N), started in …. Close it, or move Privora with PRIVORA_SANDBOX_PORT, and try again." The other program is left running. |
| Privora from **another checkout** on our port (the policy site started from the worktree on 3143) | `./stop.sh` left it alone; `./start.sh` refused, naming the process and the folder it was started in. |
| A manual leftover from this checkout (policy site started by hand, not in the PID file) | `./stop.sh` stopped it ("Stopped Privora (1 processes)"). |
| A stale PID file pointing at an unrelated `sleep` | `./stop.sh` left it running. |
| `./stop.sh` from the copy with the **default** ports while the demo stack ran on 3000/8001/8002/8450 | "Privora was not running"; the demo's four listeners and its workload were untouched. The script before this change would have stopped all of them. |
| `./stop.sh` twice | First: "Stopped Privora (5 processes)", nothing left; second: "Privora was not running." |
| Invalid or clashing ports (`PRIVORA_SANDBOX_PORT=abc`, two ports equal) | Exit 1 with the variable named, before anything starts. |
| Public site unreachable, fallback to local (see `docs/DEMO_RUNBOOK.md`) | With `POLICY_SITE_URL` set to an unreachable host the Sandbox showed `FETCH_FAILED` and kept the approved decisions (grace period). After commenting the line out and re-running with `PRIVORA_POLICY_SITE_LAN=1 --sandbox-only`, the stack was back in 9 s and all four terms read `OK` from the local site within 15 s, still approved. `https://<Wi-Fi address>:3143/robots.txt` answered 200 from the network address. |

Tests: `tests/test_ops_scripts.py` (18) covers the SQL the provisioning runs, refused role names and admin URLs, the password never appearing in a connection error, the Docker-missing hint, the registry copy (only loopback fixture addresses change; vault roots become absolute; odd folder names stay valid TOML), and a real provisioning run without Docker against PostgreSQL (when `TEST_DATABASE_URL` is set): role, database, migrations, and re-running keeps every secret and token.

Not checked: Linux (the same script; `/proc` is used when `lsof` is missing), Windows (by reading only), and a real "Docker installed but stopped" (simulated with a fake `docker`).

## Commands run

| Command | Result |
| --- | --- |
| `uv run pytest -q` (baseline, before any change) | 125 passed |
| `uv run pytest -q tests/test_edge_*.py --runxfail` (each file) | Each xfail fails on its own assertion with the actual values shown in the table |
| `uv run pytest -q` (last run) | 159 passed, 56 xfailed |
| Process slip | Commits e235c07 and 5ad1338 were made while one test XPASSed (strict), so the suite was red. I misread the result because the output went through `tail`. Fixed in the next commit. |
| `scratchpad/iso.py` (live database and secret isolation) | Cross-database connections refused; secrets distinct; 0 shared tokens |
| `scratchpad/live_iso.py` (live cross-credential checks) | 401 in all four directions; the publish step was not run |
