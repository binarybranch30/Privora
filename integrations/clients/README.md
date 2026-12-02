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
| claude.ai / Claude Desktop **custom connector** | (no file: Settings → Connectors) | Not verified. Needs a public HTTPS address on port 443; see below. |
| ChatGPT (developer mode / custom MCP) | (no file) | **Not possible yet**: ChatGPT authenticates MCP servers only with OAuth, and Privora uses bearer tokens. See below. |
| OpenAI Responses API `mcp` tool / Agents SDK `HostedMCPTool` | (no file) | Not verified. Called from OpenAI's servers: needs a public HTTPS address; the bearer token can go in `headers`. |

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

## Clients that run in the cloud (claude.ai connectors, ChatGPT, OpenAI-hosted tools)

Checked against the vendors' documentation on 2 December 2026; none of this was tried with a real account.

These clients call MCP servers **from the vendor's servers**, so `127.0.0.1` is out of reach. Claude Code, Claude
Desktop's config file (through `mcp-remote`), the Python SDK and the OpenAI Agents SDK's local `MCPServerStreamableHttp`
all run on your machine and need nothing below.

| Client | Reaches localhost? | How it authenticates | What Privora needs |
| --- | --- | --- | --- |
| claude.ai / Desktop / mobile custom connector | No: public internet, **port 443** only | OAuth, "No sign-in", or **Request headers** (beta, limited organisations; on Team/Enterprise one shared credential for everyone) | A tunnel, `LIVE_MCP_PUBLIC_HOSTS`, and a Request-headers `authorization: Bearer <token>` or OAuth |
| ChatGPT developer mode / custom MCP app | No: public HTTPS, or OpenAI's Secure MCP Tunnel | **OAuth only** (no bearer or custom header option) | A tunnel, `LIVE_MCP_PUBLIC_HOSTS`, **and OAuth 2.1 mapped to actors** (not built). `submit_task` is a write: Business or Enterprise/Edu plans |
| OpenAI Responses API `type: "mcp"` / `HostedMCPTool` | No: public internet, or Secure MCP Tunnel | `headers` (bearer works) or an OAuth `authorization` token | A tunnel and `LIVE_MCP_PUBLIC_HOSTS` |

**Steps, once a tunnel is up.** Point the tunnel at `scripts/public_gateway.py`, never at the instance itself. It
forwards only `/mcp/`, the calendar feed, Slack button callbacks and the voice-agent tools, drops cookies, and gets
404 for everything else, including the dashboard API:

```bash
uv run python scripts/public_gateway.py --upstream http://127.0.0.1:8002 --port 8470
cloudflared tunnel --url http://127.0.0.1:8470
```

The gateway rewrites `Host` to the instance's loopback address, so with it you don't need `LIVE_MCP_PUBLIC_HOSTS`
(that setting is for a tunnel pointed straight at the instance).

1. In the workspace env file, set `LIVE_MCP_PUBLIC_HOSTS=<tunnel host>`, for example `privora-demo.example.com`, and restart.
   Without it the MCP library refuses any non-loopback `Host` header (421, DNS-rebinding protection). Every request still
   needs an actor's token. This setting is proposed, awaiting the product owner's approval.
2. **claude.ai (Pro/Max):** Settings → Connectors → Add custom connector. Use URL `https://<tunnel host>/mcp/` and
   authentication **No sign-in**. Under Request headers, add `authorization` = `Bearer <actor token>` (only if your
   account shows that section). On Team/Enterprise an Owner adds it under Organization settings → Connectors.
3. **OpenAI Responses API:**
   `{"type": "mcp", "server_label": "privora", "server_url": "https://<tunnel host>/mcp/", "headers": {"Authorization": "Bearer <token>"}, "require_approval": {"never": {"tool_names": ["list_my_workflows", "check_transfer", "get_task_status", "list_my_tasks"]}}}`.
   `submit_task` keeps the default approval.
4. **ChatGPT:** wait for OAuth support in Privora. It would need:
   - a protected-resource metadata document;
   - a `WWW-Authenticate` header with `resource_metadata`;
   - an authorization server with PKCE;
   - a mapping from the signed-in person to a Privora actor.

Sources:
- https://code.claude.com/docs/en/mcp
- https://claude.com/docs/connectors/custom/remote-mcp
- https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp
- https://help.openai.com/en/articles/12584461-developer-mode-apps-and-full-mcp-connectors-in-chatgpt
- https://developers.openai.com/apps-sdk/build/auth
- https://developers.openai.com/api/docs/guides/tools-connectors-mcp
