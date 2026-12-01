# "Ask Privora": a read-only voice agent (ElevenLabs Agents Platform)

**Status: proposed, awaiting the product owner's approval (backlog I7). The tool server is built and tested; the
ElevenLabs agent itself was not created or run (no ElevenLabs account was available).**

A judge asks *"Why was Riya's code held?"* and hears the exact clause and rule:

> Riya's request to send Payment service diff to CodePilot is held. AI training: the rule, version 1, requires never used
> for training or only with opt-in consent; the terms, version 2, say may be used for training. Their words: "We may use
> customer content to train and improve our models."

(That answer is the tool server's actual output on a local instance, 1 December 2026.)

## How it is kept read-only

- Off unless `LIVE_VOICE_AGENT_TOKEN` (24+ characters, different from every other secret and token) is set in the
  workspace env file. Without it, `/api/voice-agent/*` answers 404.
- The token is accepted only on `POST /api/voice-agent/tools/<tool>`; it is not an admin session and not an MCP token
  (both refuse it with 401). 120 calls a minute at most.
- The tools only read: `status`, `held_work`, `last_change`, `why_held`, `blast_radius`, plus `request_action`, which
  always refuses and points to the dashboard. Any other tool name (`approve`, `cancel`, …) is 404 with the same refusal.
  The tests check the database is unchanged after every tool, including attempts to approve.
- Every answer carries `say`: a sentence built from stored fields and the provider's published wording, so the agent
  reads facts out rather than composing them. The model can still paraphrase; the prompt tells it not to.

## Files

- `tools.json`: the six webhook tools (`POST /v1/convai/tools`, one call per entry). `request_headers.Authorization`
  references an ElevenLabs secret whose value is `Bearer <LIVE_VOICE_AGENT_TOKEN>`.
- `agent.json`: the agent (`POST /v1/convai/agents/create`), with the prompt, first message and `tool_ids`.

Field names follow ElevenLabs' API reference as read on 1 December 2026 (`tool_config` with `type: "webhook"` and
`api_schema`; agents reference tools by `tool_ids`). Check them against the current reference before creating.

## What a real setup needs

1. An ElevenLabs account and API key (`xi-api-key`).
2. A public HTTPS address for the workspace's `/api/voice-agent/tools/` (ElevenLabs calls it from its servers), for
   example a tunnel to the demo laptop limited to that path. Privora itself stays on loopback; don't expose the dashboard
   API or MCP.
3. Create a secret in ElevenLabs holding `Bearer <token>`, create the six tools from `tools.json` with your address and
   secret id, then create the agent from `agent.json` with the returned tool ids.
4. Script the five demo questions: status, what's held, last change, why Riya's code was held, CodePilot's blast
   radius; and one request to approve, which must be refused.
