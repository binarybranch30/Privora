# 07 · An n8n AI agent governed by Privora

A chat-driven n8n AI Agent whose only way to send a document anywhere is Privora's MCP endpoint, with its own actor token. It lists its
workflows, can dry-run a transfer (`check_transfer`), and submits with `submit_task`. Privora decides: when a provider's terms break the
rule, the agent's confidential request waits (`WAITING_POLICY`) exactly like a Claude Code agent's would, and the agent is told to report that, not route around it.

**Flow:** When chat message received → AI Agent, with Anthropic Chat Model (`claude-sonnet-5-5`), Conversation memory and the **Privora MCP** tool
(MCP Client Tool, Streamable HTTP, `http://127.0.0.1:8002/mcp/`, all tools).

## Privora
Nothing to switch on: this is the ordinary MCP gateway. Add an actor and its workflows to the registry (or use an existing Sandbox actor) and take
its token from `secrets/<workspace>-actors.env`.

## Credentials
- **Privora actor token**: Bearer Auth with the actor's token. Not an automation token: those are refused on `/mcp/`.
- **Anthropic** API key (any chat model n8n supports works; the agent never decides anything).

## Try it
In the Sandbox, publish "We may use customer content to train our models" on a provider through the Policy Sandbox site, then ask the agent
to send a confidential document to that provider. Privora holds it; the change page shows the held request under the agent's actor.

## Tested
**Not verified** in a real n8n: no n8n instance or Anthropic key was available. The Privora side the agent uses (MCP `list_my_workflows`,
`check_transfer`, `submit_task`, `get_task_status` with an actor token, and a confidential request held when terms allow training) is covered by
the existing end-to-end tests in `tests/test_workspace.py`. Privora's MCP endpoint accepts only `Host: 127.0.0.1`/`localhost`; run n8n on the same machine.
