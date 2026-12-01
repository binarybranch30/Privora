# Connecting agents to Privora

Every client talks to the same MCP endpoint, `http://127.0.0.1:<port>/mcp/` (Streamable HTTP; Sandbox 8002, Production 8001),
with its **own actor token** as `Authorization: Bearer <token>`. Tokens are in the git-ignored
`secrets/<workspace>-actors.env`. The actor comes from the token; the agent sends only IDs (`workflow_id`,
`resource_id`, `client_task_id`), and Privora decides from the registry and the provider's current terms.

| Client | File | Status |
| --- | --- | --- |
| Python, official `mcp` SDK | [`python/privora_agent.py`](python/privora_agent.py) | **Verified end to end** (1 Dec 2026): against a running instance on 127.0.0.1:3162, a confidential document came back `WAITING_POLICY` / `TRAINING_ALLOWED` after the terms changed, a public one `DELIVERED`, and a wrong token was refused (401). Also run in `tests/test_integrations_clients.py`. |
| Claude Code | [`claude-code.md`](claude-code.md) | **Connection verified** (1 Dec 2026): `claude mcp list` showed `✔ Connected` with an actor token and `✘ ... HTTP 401` with a wrong one. A full agent run (`claude -p`) was **not** verified: the CLI on the test machine had no valid sign-in. |
| Claude Desktop | [`claude-desktop.json`](claude-desktop.json) | Not verified (not available on the test machine). |
| Cursor | [`cursor-mcp.json`](cursor-mcp.json) | Not verified. |
| LangChain / LangGraph (`langchain-mcp-adapters`) | [`langchain_privora.py`](langchain_privora.py) | Not verified (package not installed; not a project dependency). |
| OpenAI Agents SDK | [`openai_agents_privora.py`](openai_agents_privora.py) | Not verified (package not installed; needs an OpenAI key). |
| n8n MCP Client Tool | backlog I3.7 (Integrations A lane) | Not in this lane. |

What an agent sees: `list_my_workflows`, `check_transfer` (dry run: `WOULD_SEND`, `WOULD_WAIT`, `WOULD_BLOCK`),
`submit_task`, `get_task_status`, `list_my_tasks`. A held task waits as `WAITING_POLICY` and resumes on its own; the
agent should not resubmit it under a new `client_task_id`.

## Trying a client without the full stack

[`scratch_instance.py`](scratch_instance.py) runs the real gateway, engine, queue, receivers and MCP endpoint on
SQLite with a fictional registry, reading each service's terms from a text file you can edit:

```bash
uv run python integrations/clients/scratch_instance.py --port 3162 --dir /tmp/privora-scratch
```

It writes its admin secret and actor tokens (`riya`, `ben`) to `<dir>/secrets.env`. To see a hold, change
`<dir>/terms/coder.txt` to say `We may use customer content to train and improve our models.` and refresh CodePilot
(dashboard, or wait for the 30-second check). Never point it at real documents.
