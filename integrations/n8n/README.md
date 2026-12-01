# Privora n8n pack

Seven importable n8n workflows that react to Privora's events or call its API. Import a `.json` file in n8n
(**Workflows → Import from file**), pick the credentials it names, edit its **Config** node, then activate it.
Each workflow has its own page:

| File | What it does | Privora side |
| --- | --- | --- |
| [01-policy-change-to-chat](01-policy-change-to-chat.md) | Policy change or held work → Slack (Teams/Discord optional) with the clause diff and an "Open in Privora" button | webhook: `policy.changed`, `work.held` |
| [02-review-ticket](02-review-ticket.md) | `review.needed` → Linear issue; closed on `review.approved` | webhook: `review.needed`, `review.approved` |
| [03-audit-mirror-sheets](03-audit-mirror-sheets.md) | One Google Sheets row per decision event | webhook: any events |
| [04-daily-digest-email](04-daily-digest-email.md) | 9:00 email: what changed, what's held, what was approved, announced changes | read token |
| [05-escalation](05-escalation.md) | `work.blocked`, or more than 20 held after 10 minutes → PagerDuty (Twilio SMS optional) | webhook: `work.blocked`, `work.held`; read token |
| [06-vendor-notice-inbox](06-vendor-notice-inbox.md) | Gmail "privacy policy / terms" emails → `POST /api/notices` | refresh token; `LIVE_NOTICES=on` |
| [07-ai-agent-through-privora](07-ai-agent-through-privora.md) | An n8n AI agent that sends documents only through Privora's MCP gate | actor token |

## Privora settings

All three switches are off by default and are proposals awaiting the product owner's approval
(`docs/ARCHITECTURE_DECISIONS.md`). In the workspace env file (`.env.sandbox` or `.env.production`):

```
LIVE_EVENT_HUB=on
LIVE_WEBHOOKS=chat|https://n8n.example.com/webhook/privora-chat|policy.changed,work.held|<secret-1>;audit|https://n8n.example.com/webhook/privora-audit|*|<secret-2>
LIVE_AUTOMATION_TOKENS=on
LIVE_NOTICES=on
```

Restart the instance after editing. `GET /api/integrations` (signed in) lists the webhooks, their last delivery and
the delivery log; `POST /api/integrations/test {"target": "chat"}` sends a signed `test` event.

- **Webhooks.** One entry per workflow: `name|url|events|secret`, entries separated by `;`, events by `,`, `*` for all.
  Use a different random secret (at least 16 characters) per webhook, for example `python -c "import secrets; print(secrets.token_urlsafe(32))"`,
  and put the same value in the workflow's **Config → webhookSecret**.
- **Tokens.** Sign in to the dashboard API and `POST /api/tokens {"name": "n8n digest", "scopes": ["read"]}`. The token is shown
  once. In n8n create a **Header Auth** credential with name `Authorization` and value `Bearer <token>`, named as the workflow expects
  (`Privora read token`, `Privora notice token`). Scopes: `read`, `refresh`, `review:request`, `tasks:cancel`. No scope can approve
  terms, withdraw an approval or change the rule.
- **Actor token** (workflow 7): one actor's line in `secrets/<workspace>-actors.env`.

## How signatures are checked

Privora POSTs compact JSON with `X-Privora-Signature: sha256=<hex HMAC-SHA256 of the body>`, `X-Privora-Event` and
`X-Privora-Event-Id`. The workflows re-serialise the parsed body with `JSON.stringify` and compare HMACs in the built-in
**Crypto** node; Privora's encoding makes that identical to the raw body (tested). A bad signature gets **401** from the
**Reject** node, which Privora records and does not retry. The event id is the same on every retry, so a receiver can drop duplicates.

`verify_receiver.py` is a standard-library stand-in for an n8n webhook that checks signatures the same two ways; use it to
test a `LIVE_WEBHOOKS` entry before n8n is running:

```bash
PRIVORA_WEBHOOK_SECRET=<secret> uv run python integrations/n8n/verify_receiver.py --port 3150
```

## Reaching Privora from n8n

- Privora's MCP endpoint keeps the MCP SDK's DNS-rebinding protection: it accepts only `Host: 127.0.0.1`/`localhost`. Run n8n on the
  same machine (`npx n8n`), not in Docker with `host.docker.internal`, or put a proxy in front that sends `Host: 127.0.0.1:8002`.
- The dashboard API is the instance itself (`http://127.0.0.1:8002/api/...` for the Sandbox, `:8001` for Production). Tokens work there
  without a browser session.
- n8n must reach Privora, and Privora must reach n8n's webhook URL: `http://` is accepted only for this machine; anything else must be `https://`.

## What was and wasn't verified

**Not verified in a real n8n.** No n8n instance was available while this pack was written. What was checked (`tests/test_n8n_pack.py`):

- every file is well-formed workflow JSON (unique names and ids, valid connections, one trigger, every node reachable, credentials by name with no ids, no secrets);
- the API paths the workflows call exist in Privora;
- real Privora events, delivered over HTTP to `verify_receiver.py`, verify; a wrong secret is refused with 401 and not retried;
- the n8n signature check (HMAC of `JSON.stringify(JSON.parse(body))`, run in Node.js) matches every real delivery's header;
- every **Code** node's JavaScript, run in Node.js against real Privora events and API responses, produces the expected message, ticket plan, row, digest, incident and notice; the shaped notice is accepted by the real `POST /api/notices`.

Not checked: that n8n accepts these node type versions and parameter names (Slack 2.2, Linear 1, Google Sheets 4.5, Gmail Trigger 1.2,
PagerDuty 1, Twilio 1, Crypto 1, AI Agent 1.7, MCP Client Tool 1.1, Anthropic Chat Model 1.3), the third-party calls themselves (no Slack,
Linear, Google, PagerDuty, Twilio, Gmail or Anthropic accounts were used), and the Wait node's timing. Fix any node n8n flags after import
in `generate.py` and re-run it.
