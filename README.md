# Privora

**Turning changing privacy terms into enforceable AI-agent permissions.**

Built for **wHACKiest 2026** · **Make MCP Matter: Less Magic, More Utility**

AI agents send company documents to outside services: code to a reviewer, invoices to an extractor, tickets to a triage tool. Each service publishes terms saying what it does with that data, and those terms change. An agent's permissions usually don't. Privora sits on the MCP path between agents and services, reads each service's current published terms, and decides every transfer against the organisation's rules before any document leaves.

**Detect the change. Evaluate its relevance. Restrict only what is unauthorized. Preserve affected work. Explain every decision.**

## Feature tour

Open the dashboard at http://127.0.0.1:3000 after `start.cmd` (Windows) or `./start.sh`.

| Dashboard page | What it shows |
| --- | --- |
| **Overview** | Live gate scene: every agent transfer as delivered, held or blocked, and which agents are connected |
| **Policy changes** | Side-by-side terms diff with the exact sentences, and the **blast radius** of each change (workflows, people, held work) |
| **Upcoming changes** | Transition plans from vendor notices: alternatives checked by the engine, a checklist, deletion-request drafts and a calendar feed |
| **Privacy Autopilot** | Drop in a text file. Credentials, financial, personal and infrastructure values are found deterministically (Luhn, mod-97, context) and blocked, tokenised, masked or sent for review. Download the sanitised file. This is a preview: it isn't yet enforced in the delivery path |
| **Review queue** | Held work and versions waiting for a person, approved with written evidence |
| **Observability** | Brownie Challenge 3: requests per minute, 4xx/5xx errors, average and P95 latency, active users and agents, live request log ([guide](docs/BROWNIE_3_OBSERVABILITY.md)) |
| **Integrations** | Slack, email, ElevenLabs voice, signed webhooks, n8n workflows and automation tokens ([setup](docs/INTEGRATIONS_SETUP.md)) |

- **Reading suggestions:** for unclear wording only, Claude or Gemini (`ANTHROPIC_API_KEY` or `GEMINI_API_KEY`) suggests a reading. Each suggestion is advisory, and its quote is verified word for word against the terms.
- **Continuity:** with business hours set, held work waits for the next opening instead of expiring overnight. Each workflow can have a hold limit that escalates or cancels.
- **Explainer:** a narrated video and a team deck are in [`docs/explainer/`](docs/explainer/README.md).

## How it works

```mermaid
flowchart LR
    Agent["AI agent<br/>(own credential)"] -->|"MCP: submit_task"| Gateway["Privora gateway"]
    Gateway --> Engine["Deterministic engine<br/>+ decision trace"]
    Terms["Provider's published terms"] -->|"HTTPS fetch"| Reader["Claims reader"]
    Reader -->|"versioned claims + quotes"| Engine
    Rule["Versioned org rule"] --> Engine
    Gateway -->|"after ALLOW only"| Source["Document source<br/>(vault / GitHub MCP)"]
    Gateway -->|"MCP stdio"| Service["Receiving service"]
    Service -->|"independent receipt + result"| DB[("PostgreSQL")]
    Engine -->|"WAITING_POLICY / resume"| Queue["Durable task queue"]
```

1. **Watch.** Privora fetches each provider's terms from its own website over hardened HTTPS: an exact host allowlist, public-IP pinning, re-checked redirects and robots.txt. Every distinct text becomes a version.
2. **Read.** A deterministic reader turns the text into claims on four topics: **AI training, retention, third-party sharing and human access**. Each claim quotes the exact sentence it came from. Wording that is clearly about a topic but can't be read with confidence becomes an *unclear* claim. Privora never guesses.
3. **Decide.** The engine compares the claims with the organisation's versioned rule and records a step-by-step trace while it decides. Unclear or missing wording never counts as meeting the rule. No language model takes part in authorisation.
4. **Enforce selectively.** Only confidential work bound for the affected service waits (`WAITING_POLICY`). Public work, other services and other people keep running.
5. **Preserve and resume.** Held work is kept, with its reason. It resumes on its own when the terms meet the rule again; a version whose meaning matches an approved one carries that approval forward. It also resumes when a reviewer approves the version with evidence, such as an enterprise agreement. A delivery whose outcome is uncertain after a crash is never resent.
6. **Prove it.** Receiving services do real work, such as code findings, invoice extraction, ticket triage and contract review, and record their own receipts. The dashboard is driven only by persisted tasks, receipts and policy observations.

## One product, separate workspaces

The same code runs as one instance per workspace. Each instance has its own PostgreSQL database and role (`privora_<workspace>`), its own admin and agent credentials, and its own registry file. A change in one workspace can never touch another's approvals or audit.

| Workspace | What it is | Registry |
| --- | --- | --- |
| **Production** | Real providers' published terms. It starts empty: select **Add a service** and enter any provider's website, and Privora finds its data terms; or pick one of the checked suggestions (Anthropic, OpenAI, Google Vertex AI, Azure OpenAI, Notion, Slack and more). GitHub is the document source. A version whose published terms clearly meet every requirement is approved automatically; anything else, including terms that don't state one of the four topics, waits for a reviewer, who approves it against the organisation's own agreement. The rule can be changed from the dashboard; each change is a new rule version. | [`workspaces/production.toml`](workspaces/production.toml) |
| **Northstar Sandbox** | A fictional company: 8 employees continuously sending real documents to 9 fictional services (CodePilot, FinanceParse, SupportFlow, DocMind, TranslateX, MeetingIQ, VectorVault, MarketForge and VoiceForge, whose meeting recordings are treated as voice data). Their terms are published on the independent **Policy Sandbox** site, which anyone with the passcode can edit. | [`workspaces/sandbox.toml`](workspaces/sandbox.toml) |

*The providers in the Sandbox are controlled; the enforcement is not simulated.* Privora discovers a judge's edit the same way it would discover a real provider's update: by fetching the public page.

## Watch real providers

1. Open the dashboard. It starts in **Production**.
2. Open **Services**, select **Add a service** and enter the provider's website, for example `openai.com`.
3. Privora looks through the site (its links, legal and trust pages, and sitemap) for the document that governs your content: data processing, business, API or AI-data terms rank above consumer privacy policies. When it's sure, it tracks that page and says why it chose it. When it isn't, it tracks nothing and shows what it found so you can pick the page or paste its address.
4. It shows what the terms say about AI training, retention, sharing and human access, each with the sentence it came from. Pages it can't read are named with the reason, for example a robots.txt refusal or a page that needs JavaScript.
5. Open the provider in **Services** to see the full text, the quotes, its version history, and to review and approve it with evidence or remove it.

The suggested pages were checked by hand against what the reader extracts. Their readings are covered by tests built from their real sentences in [`tests/test_claims.py`](tests/test_claims.py).

## Try the sandbox

1. Open the dashboard and switch to **Northstar Sandbox** in the sidebar. Press **Start the team** to begin the employees' everyday work; the **Test Privora yourself** panel on Home walks through the rest. Enforcement is always on; the button only starts the workload.
2. Open the **Policy Sandbox** site, choose a service, select **Edit**, and change its terms in your own words. For example: *"We may use customer content to train our AI models"* or *"We retain customer content for 365 days."* Then publish.
3. Within seconds Privora reads the new version. That service's confidential requests park at the gate in amber. Everything else keeps flowing.
4. Open **Policy changes** for the clause before and after, the rule it breaks, who is affected, and the decision trace. Approve the version with evidence or cancel the held requests from the same page; **Requests** lists every decision.
5. Select **Revert to the original terms** on the site. The approval carries forward and the held work is delivered.

Wording Privora can't read with confidence, such as *"We may keep some information for an extended period"*, is held as **unclear** rather than guessed at. That is a designed outcome.

| Service | What it does with a delivered document | Who sends what |
| --- | --- | --- |
| CodePilot | Code review: findings with line, rule and severity | Riya (pull requests), Dev (open-source SDK) |
| FinanceParse | Invoice fields, line items and total checks | Priya |
| SupportFlow | Ticket category, priority and route | Arjun |
| DocMind | Contract review and summaries | Meera, Kabir, Rahul, Neha |
| TranslateX | Glossary translation to German or Spanish, with coverage and untranslated terms | Rahul (proposal), Kabir (landing page) |
| MeetingIQ | Minutes: attendees, actions with owners and due dates, decisions, open questions | Dev, Neha |
| VectorVault | Search indexing: section-aware chunks, counts, duplicates | Riya (runbooks), Dev (SDK docs) |
| MarketForge | Copy checks: unsupported claims, risky terms, readability, brand spelling | Kabir |
| VoiceForge | Meeting recordings: speakers, talk time, decisions, what the recording contains | Rahul (sales calls), Dev (public webinar) |

Every service has confidential work, so any of them can show a hold. VoiceForge's recordings are synthetic transcripts with recording metadata standing in for audio. To try voice data, publish *"We may use customer audio recordings and voice data to train and improve our AI models."* on VoiceForge: Rahul's recordings wait, Dev's public webinar keeps going.

**Between testers**, reset in one command: `uv run python -m workspaces.sandbox.reset`. The site publishes every service's original terms as a new revision (history is kept) and signs testers out; Privora's Sandbox cancels held requests with reason `SANDBOX_RESET` (they stay in **Requests** and the audit) and re-reads every service at once. The site also has a **Reset** page (`/reset`, passcode-gated), and `/qr` shows its address as a QR code for judges' phones.

## Quick start (local)

**Install once** (Windows or macOS): [Git](https://git-scm.com/downloads), [Docker Desktop](https://www.docker.com/products/docker-desktop/), [Node.js 24 LTS](https://nodejs.org/) and [uv](https://docs.astral.sh/uv/getting-started/installation/). You don't need to install Python yourself, because uv fetches 3.12. Start Docker Desktop before running Privora.

**Then, one command:**

```
git clone https://github.com/binarybranch30/Privora.git
cd Privora
.\start.cmd        # Windows
./start.sh         # macOS or Linux
```

The first run takes a few minutes. It starts the database, installs Python and dashboard dependencies, creates the local certificate, provisions both workspaces (database, role, secrets, agent tokens and migrations), starts everything and opens the dashboard. Later runs take about 20 seconds.

| Windows | macOS / Linux | What it does |
| --- | --- | --- |
| `.\start.cmd` | `./start.sh` | Set up anything missing, then (re)start the whole stack. Run it again after every `git pull`; it installs new dependencies and applies new migrations. |
| `.\start.cmd -SandboxOnly` | `./start.sh --sandbox-only` | Skip the Production instance. Uses less memory and works offline. |
| `.\start.cmd -NoBrowser` | `./start.sh --no-browser` | Don't open the dashboard. |
| `.\stop.cmd` | `./stop.sh` | Stop everything. |

| What | Where |
| --- | --- |
| Dashboard | http://127.0.0.1:3000 (switch workspace in the sidebar) |
| Policy Sandbox site | https://127.0.0.1:8450 (the passcode is printed at startup and kept in `secrets/policy-site.env`; accept the browser's warning about the local certificate) |
| Sandbox instance / MCP | http://127.0.0.1:8002/api, http://127.0.0.1:8002/mcp/ |
| Production instance / MCP | http://127.0.0.1:8001/api, http://127.0.0.1:8001/mcp/ |
| Logs | `logs/<component>.log` (`policy-site`, `sandbox`, `production`, `workload`, `dashboard`) |

If something fails, the launcher names the step and shows the end of the relevant log. Common fixes: start Docker Desktop, or close whatever is using port 3000, 8001, 8002 or 8450.

**Public Policy Sandbox site (optional).** So judges can edit the fake providers' terms from their own phones, deploy `policy_site/` to Render with the included `render.yaml` (Render → New → Blueprint → this repository; set `POLICY_SITE_PASSCODE` when asked). Then add `POLICY_SITE_URL=https://<your-service>.onrender.com` to `secrets/policy-site.env` and restart with the launcher: the Sandbox now reads the public site. Delete that line and restart to go back to the local site. Render's free tier sleeps after about 15 minutes idle (open the site once before presenting). The site keeps revisions and sign-ins in the SQLite file named by `POLICY_SITE_DB`: on a plan with a persistent disk, mount one (for example at `/var/data`) and set `POLICY_SITE_DB=/var/data/policy-site.db`, and edits survive restarts and redeploys; on the free plan the file is in `/tmp` and is lost on restart. At startup the site seeds any service it hasn't seen and moves a service to a newer baseline file only while it still shows baseline terms, so a redeploy never overwrites a judge's edit. Set `POLICY_SITE_PUBLIC_URL` so `/qr` shows the public address.

Generated secrets live in the git-ignored files `.env.<workspace>` and `secrets/`. The launcher signs the local browser in automatically on loopback; keep that off anywhere shared.

<details>
<summary>What the launcher runs (manual setup)</summary>

```bash
docker compose up -d --wait
uv sync --locked --python 3.12
npm ci --prefix frontend                                          # npm.cmd in Windows PowerShell
uv run python -m scripts.make_dev_cert certs/policy-site          # local certificate, 127.0.0.1 only
uv run python -m scripts.provision_workspace sandbox --fixture-ca "$PWD/certs/policy-site.crt"
uv run python -m scripts.provision_workspace production           # policy hosts come from workspaces/production.toml
```

It then starts the policy site (:8450), the Sandbox (:8002) and Production (:8001) instances, the Northstar workload and the dashboard (:3000) as background processes. See [`start.sh`](start.sh) (macOS / Linux) and [`scripts/start.ps1`](scripts/start.ps1) (Windows).
</details>

### Connecting an agent

Each actor in a registry gets its own bearer token in `secrets/<workspace>-actors.env`. An MCP client connects to `/mcp/` with that token and uses these tools:

| Tool | Purpose |
| --- | --- |
| `list_my_workflows` | Workflows and registered documents this actor may submit |
| `submit_task(workflow_id, resource_id, client_task_id)` | Submit work. It is idempotent per `client_task_id`. |
| `get_task_status(task_id)` / `list_my_tasks` | Status, reason and the receiving service's result. Waiting is never reported as delivered. |

The client sends only IDs. Classification, document location and destination always come from the registry, never from the agent.

**Claude Code as the agent (Production).** The launcher (`start.cmd` or `start.sh`) prints a one-time command that connects Claude Code to Production as the `claude-code` actor:

```bash
claude mcp add --transport http privora http://127.0.0.1:8001/mcp/ --header "Authorization: Bearer <token>"
```

Then ask Claude Code in plain words, for example *"Use privora to send the order service code for code review."* Production's documents are in `workspaces/production/vault/`; they go to Anthropic API workflows. Without a key, Privora's local stand-in processes them. To send allowed work to the real Anthropic API, add `ANTHROPIC_API_KEY=...` (and optionally `ANTHROPIC_MODEL`, default `claude-sonnet-5-5`) to the git-ignored `.env.production` and restart. Every delivered task reports who actually processed it (`delivery.handled_by`) and whether it left the machine.

## Verification

```bash
uv run pytest -q                                   # claims reader, engine, queue, gateway, MCP auth, discovery, fetcher
npm --prefix frontend run lint                     # npm.cmd in Windows PowerShell
npm --prefix frontend run build
uv run python -m workspaces.sandbox.check_baselines   # every Sandbox baseline policy meets the rule with no unclear wording
```

The end-to-end tests run real vault and receiver subprocesses through hold, resume, carry-forward, reviewer approval, idempotent submission, crash recovery and per-actor MCP authorisation. After the claims reader improves, re-read stored versions without changing approvals:

```bash
PRIVORA_LIVE_CONFIG=.env.production uv run python -m privora.live_setup reinterpret            # macOS / Linux
$env:PRIVORA_LIVE_CONFIG = ".env.production"; uv run python -m privora.live_setup reinterpret  # Windows PowerShell
```

## Security model and limits

- **Trust boundary.** Privora controls transfers that go through its gateway. Direct API calls, copy and paste, and other tools are outside it.
- **Trusted metadata.** Agents cannot declare sensitivity; classification and bindings come only from the registry.
- **Deterministic authorisation.** The decision is rule evaluation over extracted claims, with a stored trace. No language model reads the terms or takes part in a decision.
- **Public terms are not your contract.** That's why Production requires a reviewer to approve each version. A reviewer's approval is an attestation and is shown as such in every trace.
- **Data already sent can't be recalled.** Deliveries made under an earlier version are listed as review candidates.
- **Local trust model.** This is a hackathon prototype. Receivers write receipts to the instance's own database, and the instances assume loopback with one worker each. It has not been hardened for production deployment.

## Documentation

| Read | For |
| --- | --- |
| [ONBOARDING.md](ONBOARDING.md) | New team members: setup, ownership, git workflow |
| [docs/DEMO_RUNBOOK.md](docs/DEMO_RUNBOOK.md) | Presenting the demo, and what to do when something breaks |
| [docs/JUDGE_QA.md](docs/JUDGE_QA.md) | MCP basics, our tools, edge cases and limits |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/SECURITY_MODEL.md](docs/SECURITY_MODEL.md), [docs/API_CONTRACTS.md](docs/API_CONTRACTS.md) | How it works |
| [docs/VERIFICATION.md](docs/VERIFICATION.md) | What has been tested and run, with results |
| [docs/ARCHITECTURE_DECISIONS.md](docs/ARCHITECTURE_DECISIONS.md) | Approved design decisions, oldest first |

## Repository

| Path | Responsibility |
| --- | --- |
| `privora/app.py` | One workspace instance: dashboard API, policy monitor, task worker, MCP gateway |
| `privora/claims.py`, `engine.py`, `policy_state.py` | Claims reader, decision engine with trace, versions and approvals |
| `privora/tasks.py`, `vault.py`, `downstream.py`, `processors.py` | Durable queue, document source, receiving services and their processing |
| `privora/registry.py`, `workspaces/` | Workspace configuration |
| `privora/live_fetch.py`, `live_connector.py`, `live_archive.py` | Hardened HTTPS fetch, GitHub MCP connector, Open Terms Archive import |
| `privora/workload.py` | Sandbox employees, as an ordinary MCP client |
| `policy_site/` | Independent Policy Sandbox website |
| `frontend/` | Next.js dashboard |
| `migrations/`, `scripts/`, `tests/`, `docs/` | Schema, tooling, tests, design decisions |

## Libraries, services and tools used

Everything below is publicly available. Versions are pinned in `pyproject.toml` / `uv.lock` and `frontend/package.json` / `package-lock.json`.

| Area | Used |
| --- | --- |
| Backend (Python 3.12) | [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) (Streamable HTTP and stdio), FastAPI, Uvicorn, Pydantic, SQLAlchemy, Alembic, psycopg, HTTPX, Beautiful Soup, python-dotenv |
| Tests | pytest, pytest-asyncio |
| Dashboard | Next.js, React, TypeScript, Lucide icons, Geist font, Tailwind CSS (build tooling; styles are hand-written CSS), ESLint |
| Infrastructure | Docker Compose, PostgreSQL 17 (official image), uv, OpenSSL (local certificate) |
| External data | Providers' public terms pages, fetched live; optional import of history from [Open Terms Archive](https://opentermsarchive.org) |
| AI tools | Claude Code was used as a coding assistant during development. Claude Code is also the example MCP agent in Production. No language model takes part in Privora's decisions. |

The architecture, decision logic and integration are our own; see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

**License:** No license file is included.

<!-- whackiest:begin fingerprint=6ef9899dc031 source=rules -->

## Project profile

_This section is generated by the wHACKiest README generator from the repository's contents. Edit outside it; changes inside are replaced on the next run._

**Project type:** security · **Built with:** Alembic, Claude API, FastAPI, HTTPX, Model Context Protocol, Next.js, PostgreSQL, Pydantic, React, SQLAlchemy, Tailwind CSS, Uvicorn, Docker, GitHub Actions · **Problem statement:** [PRODUCT.md](PRODUCT.md)

## How enforcement works

| Module | What it does |
| --- | --- |
| `integrations/clients/langchain_privora.py` | NOT VERIFIED. |
| `integrations/clients/openai_agents_privora.py` | NOT VERIFIED. |
| `integrations/clients/python/privora_agent.py` | Submit one registered document through Privora with the official `mcp` Python SDK, and report what happened. |
| `integrations/clients/scratch_instance.py` | A throwaway Privora instance for trying agent clients and integrations on one machine. |
| `integrations/n8n/generate.py` | Generate the n8n workflow pack in integrations/n8n/*.json. |
| `integrations/n8n/verify_receiver.py` | A local stand-in for an n8n webhook: receives Privora events and verifies their signatures. |
| `policy_site/app.py` | Policy Sandbox: public terms pages for fictional AI services, with a judge editor. |
| `policy_site/qr.py` | A small QR code encoder (byte mode, error correction level M, versions 1-10), drawn as SVG. |
| `privora/alerts.py` | Tell people when a policy change makes work wait. |
| `privora/anthropic_receiver.py` | Send already-authorized work to the Anthropic Messages API. |
| `privora/app.py` | Privora workspace instance: dashboard API, policy monitor, task worker and MCP gateway. |
| `privora/automation.py` | Integrations for one workspace instance: the event hub, automation tokens and the vendor-notice inbox. |
| `privora/calendar_feed.py` | Calendar feed (iCalendar, RFC 5545) for upcoming terms changes and deletion-request follow-ups. |
| `privora/claims.py` | Deterministic extraction of data-use claims from privacy-policy text. |
| `privora/continuity.py` | Keep work moving when terms change at a bad time (proposed, awaiting approval). |
| `privora/discovery.py` | Find the document that governs what a provider does with customer data, starting from its website. |

More in [Architecture](docs/ARCHITECTURE.md), [Architecture decisions](docs/ARCHITECTURE_DECISIONS.md).

## Features

- **MCP server "Privora"** — Privora workspace instance: dashboard API, policy monitor, task worker and MCP gateway: `list_my_workflows` (list my workflows); `check_transfer` (check a transfer (dry run)); `submit_task` (submit a document); `get_task_status` (get a task's status); `list_my_tasks` (list my tasks); `get_workload_session` (sandbox workload status)
- **MCP server "Privora receiver"** — Receiving service process: `analyze_content` (record a transfer receipt and return a word count); `process` (process authorized content and record the receipt)
- **MCP server "Privora vault"** — Private document vault, served over MCP stdio to the gateway only: `get_document` (return a registered vault document if its content still matches the expected hash)
- **HTTP API of Privora workspace instance** (`privora/app.py`, 36 endpoints):
  - `/api/services` (8): services, service detail, blast radius, refresh service, review, revoke and 2 more
  - `/api/changes` (3): changes, change detail, cancel held
  - `/api/sanitize` (3): sanitize config, sanitize preview, sanitize sessions. Privacy Autopilot: deterministic detection and sanitisation of sensitive data in an outgoing payload.
  - `/api/tasks` (3): tasks, task detail, cancel. Durable task pipeline: admit, hold, resume and deliver work through the gateway.
  - `/api/providers` (2): add provider, remove provider
  - `/api/rules` (2): rules, change rule
  - `/api/session` (2): logout, login
  - `/api/workload` (2): stop workload, start workload. Northstar workload generator: the fictional employees, acting as ordinary MCP clients.
  - `/api/activity` (1): activity. Decisions per minute for a recent window (delivered, held, blocked), plus the policy changes observed in it, so a chart can show work being held from the moment terms changed.
  - `/api/agents` (1): recent agents. People whose agents called Privora's MCP tools recently, and which tools.
- **HTTP API of Integrations for one workspace instance** (`privora/automation.py`, 20 endpoints):
  - `/api/notices` (4): notices, receive notice, upcoming, notice. Vendor-notice inbox: "we're updating our privacy policy" emails.
  - `/api/tokens` (4): list tokens, create token, token uses, revoke token. Scoped automation tokens for inbound calls (n8n, scripts, a read-only voice agent).
  - `/api/transitions` (3): transitions, transition, draft deletion
  - `/api/calendar` (2): calendar, calendar feed for apps
  - `/api/deletion-requests` (2): deletion requests, update deletion
  - `/api/integrations` (2): integrations, send test
  - `/api/calendar.ics` (1): calendar file
  - `/api/continuity` (1): continuity. Keep work moving when terms change at a bad time (proposed, awaiting approval).
  - `/api/services` (1): request review. Ask for a person to review a service's current terms.
- **HTTP API of Policy Sandbox** (`policy_site/app.py`, 16 endpoints):
  - `/edit` (3): editor, publish revision, revert
  - `/p` (2): history, policy
  - `/reset` (2): reset form, reset page
  - `/api/reset` (1): reset api. `Authorization: Bearer <reset passcode>`; add `?sign_out=1` to end every editor session too.
  - `/api/revisions` (1): revision list
  - `/api/status` (1): status. Which revision of each service's terms is live, and which judge session published it.
  - `/login` (1): login
  - `/logout` (1): logout
  - `/qr` (1): qr page. A small QR code encoder (byte mode, error correction level M, versions 1-10), drawn as SVG.
  - `/qr.svg` (1): qr svg
- **HTTP API of Outgoing integrations** (`privora/integrations/__init__.py`, 16 endpoints):
  - `/api/integrations` (14): email status, email blast notice, email digest, email review request, email test, email weekly and 8 more
  - `/api/voice-agent` (2): voice agent tools, voice agent call
- **Commands:** `python -m privora.live_setup migrate`; `python -m privora.live_setup reinterpret` (re-read every stored policy version with the current claims reader); `python -m privora.live_setup import-archive`

<!-- whackiest:end -->
