# Privora team onboarding

Privora is an MCP gateway that reads AI providers' published terms and decides, before any document leaves, whether a transfer is allowed by the organization's rule. Work that isn't allowed waits and resumes on its own; every decision is explained.

## 1. Set up (about 15 minutes, once)

Install: [Git](https://git-scm.com/downloads), [Docker Desktop](https://www.docker.com/products/docker-desktop/), [Node.js 24 LTS](https://nodejs.org/), [uv](https://docs.astral.sh/uv/getting-started/installation/). Start Docker Desktop. Then:

```powershell
git clone https://github.com/binarybranch30/Privora.git
cd Privora
.\start.cmd      # Windows
./start.sh       # macOS (if it says "permission denied": bash start.sh)
```

The dashboard opens at http://127.0.0.1:3000. Stop with `.\stop.cmd` or `./stop.sh`. To use less memory: `.\start.cmd -SandboxOnly` or `./start.sh --sandbox-only`. Run the start command again after every `git pull`.

No Docker? Install PostgreSQL (`brew install postgresql@17 && brew services start postgresql@17` on a Mac), then `./start.sh --no-docker` (or `.\start.cmd -NoDocker` with `PRIVORA_DATABASE_ADMIN_URL` set). To run a second copy next to the first, move its ports with `PRIVORA_DASHBOARD_PORT`, `PRIVORA_SANDBOX_PORT`, `PRIVORA_PRODUCTION_PORT` and `PRIVORA_POLICY_SITE_PORT`; the scripts only ever stop their own copy. Details at the top of `start.sh`.

Do the first run at home: it downloads the database image and all dependencies, and the event rules forbid heavy downloads on the venue network.

## 2. See it work (20 minutes)

Follow [`docs/DEMO_RUNBOOK.md`](docs/DEMO_RUNBOOK.md) once yourself: add a provider in Production, then break and restore a policy in the Sandbox and watch the work wait and resume.

## 3. Learn enough to answer judges

Everyone, including design, should be able to explain what MCP is and what our tools do. Read [`docs/JUDGE_QA.md`](docs/JUDGE_QA.md), then the official [MCP introduction](https://modelcontextprotocol.io/introduction). The online-round feedback was that we didn't know our own tools and edge cases; that page is the answer.

## 4. Who owns what

| Person | Area | Main files |
| --- | --- | --- |
| Naitik | Integration, priorities, demo and pitch; merges pull requests | everything |
| Aditi | Dashboard and Policy Sandbox design, slides | `frontend/app/globals.css`, `frontend/components/`, HTML in `policy_site/app.py` |
| Sarthak | Hosting the Policy Sandbox site, Production's real GitHub workflow, failure drills | `scripts/`, `workspaces/production.toml` |
| Astitva | Claims reader and discovery quality, tests, judge Q&A | `privora/claims.py`, `privora/discovery.py`, `tests/` |

## 5. How we work in git

- Never commit to `master` directly. Branch per task: `aditi/board-polish`, `astitva/reader-edge-cases`.
- Pull `master` before you start: `git pull origin master`.
- Keep pull requests small; Naitik reviews and merges. Merge at least by lunch and again before the final rehearsal.
- Before opening a pull request, run:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend run build
```

- Install the commit hooks once (`python3 tools/whackiest/whackiest.py install`); messages follow `<prefix>: <description>`. See [`CONTRIBUTING.md`](CONTRIBUTING.md).
- Never commit `.env.*` or `secrets/`. If you use a coding agent, it follows [`AGENTS.md`](AGENTS.md).
- In the last hours before presenting: fixes only, no new features.

## 6. Where things are

| Path | What it is |
| --- | --- |
| `privora/app.py` | One workspace instance: dashboard API, monitor, task worker, MCP gateway |
| `privora/claims.py`, `engine.py`, `policy_state.py` | Reading terms, deciding transfers, versions and approvals |
| `privora/discovery.py`, `live_fetch.py` | Finding a provider's terms; the hardened fetcher |
| `privora/tasks.py`, `vault.py`, `downstream.py`, `processors.py` | Queue, document source, receiving services |
| `workspaces/` | Production and Sandbox configuration |
| `policy_site/` | The editable Policy Sandbox website |
| `frontend/` | The dashboard |
| `docs/` | Architecture, security model, API, verification, demo runbook, judge Q&A |
