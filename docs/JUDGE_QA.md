# Judge Q&A

Every answer here is true of the code in this repository. Where something is a limit, say so plainly.

## MCP basics

**What is MCP?**
The Model Context Protocol: an open standard for connecting AI applications to tools and data. A *host* (an AI app) runs *clients*; each client holds a session with one *server*. Messages are JSON-RPC 2.0. A session starts with `initialize`, where both sides negotiate the protocol version and capabilities, then the client lists and calls what the server offers.

**What can a server offer?**
Three primitives: *tools* (actions the model can call, like `submit_task`), *resources* (data the client can read), and *prompts* (reusable templates). Privora offers only tools, because what an agent does here is an action, sending work, with side effects and a result.

**Which transports, and why both?**
- *Streamable HTTP* for agents → Privora at `/mcp/`: agents are remote clients, and HTTP lets us authenticate every request with a bearer token.
- *stdio* for Privora → document source and Privora → receiving service: those run as local subprocesses Privora starts itself, so stdio needs no network listener and no extra credentials.

So Privora is both an MCP **server** (to agents) and an MCP **client** (to the vault and the receivers).

**How is an agent authenticated? MCP doesn't define that.**
Right, so we do it at the HTTP layer. Each employee's agent has its own bearer token; Privora stores only its SHA-256 hash and resolves the actor in middleware before the tool runs. The tool reads the actor from the request, never from its arguments. (`privora/app.py`, `privora/registry.py`)

## Our tools

| Tool | Why it exists |
| --- | --- |
| `list_my_workflows` | An agent discovers what it is allowed to do. It sees only its own workflows and documents. |
| `submit_task(workflow_id, resource_id, client_task_id)` | The agent sends **IDs only**, so it can't lie about how sensitive a document is or where it goes: classification, document location and destination come from the registry. `client_task_id` makes retries safe. |
| `get_task_status` / `list_my_tasks` | Work is asynchronous. A held task reports "waiting", never a fake success or a hard failure. |
| `check_transfer(workflow_id, resource_id)` | A dry run: "would this go through right now, and why?" It runs the same evaluation the worker uses and returns `WOULD_SEND`, `WOULD_WAIT` or `WOULD_BLOCK` with the full trace. It creates no task and sends nothing, and it is only advice: the provider's terms, an approval or the rule can change before `submit_task` is processed. |
| `get_workload_session` | Sandbox only: lets the simulated employees know whether the organization is "working". |

**What do the tool annotations say?**
MCP lets a tool declare hints so a client knows how careful to be. The five reading tools are `readOnlyHint` and closed-world (they change nothing and reach nothing outside Privora). `submit_task` is not read-only, not destructive, `idempotentHint` (the same `client_task_id` returns the same task) and `openWorldHint` (it can send a document off this machine). Hints are for clients; Privora's own checks never rely on them.

**What happens when an agent gets something wrong?**
The tool returns an MCP error (`isError`) that says what to do next, for example "Workflow not available to this actor: call list_my_workflows" or "use a new client_task_id for a new request". Another agent's task looks exactly like a task that doesn't exist, so IDs can't be probed.

**What can an agent deliberately not do?**
Choose a document's classification, location or destination; approve a provider; change the rule; see another agent's tasks; cancel a task (a reviewer does that); or learn the outcome of a delivery that never produced a receipt. Those belong to the registry, reviewers and the receiving service.

**Why not proxy the provider's API call straight through?**
A synchronous proxy can only say yes or no on the spot. With tasks, work that isn't allowed right now *waits* (`WAITING_POLICY`) and resumes on its own when the terms are acceptable again. That is how blocking avoids breaking pipelines.

**Why doesn't the agent just send the document?**
Because then the agent decides what's sensitive and where it goes. Here the agent names a registered document and workflow; Privora reads the document from the source itself, and only after the decision is ALLOW.

## How the decision is made

**What is "deterministic" about it?**
The same terms and the same rule always give the same decision. The reader is a set of rules (`privora/claims.py`) that turns sentences into claims on four topics: AI training, retention, sharing, human access. Each claim keeps its exact sentence. The engine (`privora/engine.py`) compares claims with the organization's versioned rule and records every step as a trace. No language model is involved in authorization.

**What if the wording is ambiguous?**
It becomes an *unclear* claim, and unclear never counts as meeting the rule, so confidential work waits. The dashboard shows the exact sentence so a person can judge it. We'd rather hold than guess.

**What happens when a provider changes its terms?**
A new version is stored. If its *meaning* (the claims, fingerprinted as `claims_digest`) is the same as an approved version, the approval carries forward and nothing stops. If it now breaks the rule, only confidential work to that provider waits; everything else keeps running. Reverting the terms resumes the work automatically.

**Are the policies really fetched?**
Yes, live over HTTPS from each provider's own website, every 15 minutes in Production. The Sandbox providers are fictional, but their terms are served by a separate website the judges can edit, and Privora discovers an edit exactly the way it would discover a real provider's update: by fetching the page.

**How does Privora find the right document from just a homepage?**
It looks through the company's own site (homepage links, legal and trust pages, sitemaps), ranks pages by kind (data processing, business, API and AI-data terms above consumer privacy policies), then by what the reader finds in them. It tracks a page on its own only when it is sure; otherwise it shows what it found and asks. (`privora/discovery.py`)

## Edge cases

| Situation | What happens | Where |
| --- | --- | --- |
| Provider's site is down or the page can't be read | The last version read keeps deciding for a grace period (2 hours in Production), and the trace says the latest read failed. If it's still unreadable after that, confidential work waits (`POLICY_UNAVAILABLE`) until it reads again; public work continues. Drilled live on 30 Nov. | `tasks.py` `fresh`, `engine.py` |
| Terms change to something the rule forbids | Only that provider's confidential work waits, with the reason and the sentence | `policy_state.py`, `tasks.py` |
| Same meaning, different wording | Approval carries forward; nothing stops | `policy_state.py` |
| Vague wording | Held as unclear, never guessed | `claims.py` |
| Privora crashes mid-delivery | The task is marked `INTERRUPTED` and never resent, because we can't know whether it arrived | `tasks.py` `recover` |
| Agent retries the same submission | Same `client_task_id` returns the same task; no duplicate | `tasks.py` `submit` |
| Agent uses another employee's workflow | Rejected: the actor comes from the token | `app.py`, `tasks.py` |
| Agent claims a document is public | Impossible: classification comes from the registry | `registry.py` |
| A delivery is claimed but didn't happen | The dashboard counts deliveries only from receipts written by the receiving service; a request ID can have only one receipt (primary key) | `downstream.py` |
| A policy page redirects to another site | Refused; redirects are re-checked against the allowed hosts | `live_fetch.py` |
| A URL points at an internal address | Refused: only public IP addresses, resolved once and pinned | `live_fetch.py` |
| A site's robots.txt disallows us | Not fetched; the dashboard says why | `live_fetch.py` |
| A provider publishes in another language | Discovery prefers the English copy | `discovery.py` |
| A reviewer has an enterprise agreement the public terms don't show | They approve that exact version with written evidence; the trace marks it as an attestation | `app.py` review |

## Limits (say these before you're asked)

- Privora only controls transfers through its gateway. Direct API calls, copy and paste, or other tools are outside it.
- Data already delivered can't be recalled; deliveries under earlier terms are listed for review.
- Published terms are not your contract. That's why Production requires a reviewer.
- Pages that need JavaScript to render, and sites whose robots.txt refuses us, can't be read.
- Terms spread across several pages are read one page at a time.
- In Production, only Anthropic is wired to receive work, and until an API key is configured the work is done by Privora's local stand-in service, not by Anthropic. Providers added from the dashboard are watched but receive nothing until a workflow is configured.
- It's a prototype: one worker per instance, run on one machine.
- Prompt injection inside a document isn't Privora's job: it controls *where* data may go, not what a model does with it.

## Stack

Python 3.12, FastAPI, the official MCP Python SDK (Streamable HTTP and stdio), SQLAlchemy and Alembic on PostgreSQL, HTTPX and Beautiful Soup for fetching, Next.js and React for the dashboard, Docker Compose for the database, pytest for tests.
