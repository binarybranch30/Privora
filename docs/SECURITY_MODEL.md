# Security model

## What Privora controls

Privora decides transfers that go through its gateway. An agent that calls a provider directly, a person who pastes a document into a chat, or another tool is outside that boundary. Data already delivered can't be recalled; deliveries made under an earlier version of the terms are listed for review.

## Trusted and untrusted inputs

| Input | Trust |
| --- | --- |
| Registry file (`workspaces/*.toml`): rule, documents, classifications, workflows, destinations | Trusted configuration, changed through the repository |
| MCP client arguments | Untrusted. An agent sends only IDs (`workflow_id`, `resource_id`, `client_task_id`); classification, document location and destination come from the registry. A workflow belongs to one actor; another actor's token can't use it. |
| Provider terms | Untrusted text. Read by a deterministic reader; every claim carries its exact sentence. |
| Receiver receipts | Written by the receiving service into the instance's own database |
| Provider API responses (Anthropic receiver) | Untrusted output, stored as the task's result. Never read by the engine; it can't affect any decision |
| Slack button callbacks (proposed, off by default) | Untrusted. Accepted only with a valid Slack signature under five minutes old; recorded, and can only keep work held or ask for a review, never approve |
| Voice agent tool calls (proposed, off by default) | Untrusted questions with their own token, valid only on the read-only tools; no tool changes state |

## Authorization

- Deterministic. A decision is rule evaluation over extracted claims with a stored, step-by-step trace. No language model takes part. Unclear or missing wording never counts as meeting the rule.
- Approvals are per provider and tied to one exact version. A changed meaning needs a new approval; the same meaning carries the old approval forward.
- Automatic approval only when the published terms clearly meet every requirement; "not stated" or unclear never qualifies. Anything else needs a reviewer's approval with written evidence (published terms may not describe an organization's own agreement), shown as an attestation in every trace.
- The rule is versioned and changed only by an authenticated admin with a written reason; a version never changes once created, and every decision records the rule version it was made under. A stricter rule withdraws automatic approvals that no longer meet it; a reviewer's attestation stays.
- When terms can't be read, the last version read successfully keeps deciding for the workspace's grace period (`stale_seconds`: Production 2 hours, Sandbox 5 minutes), and the trace says so. After that, confidential work waits (`POLICY_UNAVAILABLE`) until the terms are read again; public work continues. Waiting work is kept and resumes; nothing fails over to another provider, unless the proposed, off-by-default `reroute` setting is on, and then only to an alternative registered for that workflow that the engine allows at that moment.

## Fetching the web

Every request goes through `live_fetch.fetch_page`: HTTPS on port 443 only, no credentials in URLs, host allowlist enforced on every redirect, DNS resolved once and only public addresses accepted (then pinned with SNI), robots.txt respected, 4 MB cap.

- Registry providers are limited to `LIVE_POLICY_HOSTS`, derived from the registry by provisioning.
- A provider added from the dashboard is limited to its own registrable domain and subdomains. Discovery is limited to the domain entered plus the domain its homepage lands on. Shared hosting suffixes (`vercel.app`, `github.io`, `co.uk` and similar) are never treated as one company. A robots.txt redirect may be followed to another domain to read the robots file only.
- Adding providers is an authenticated admin mutation, only in a `production` workspace, capped at 60.
- The loopback fixture exception (`https://127.0.0.1/p/<slug>/privacy`, own CA) exists only for Sandbox providers marked `fixture = true`.

## Isolation and secrets

Each workspace is a separate instance with its own database, role, admin secret, MCP secret and agent tokens. Agent tokens are stored only as SHA-256 hashes. Secrets live in git-ignored `.env.<workspace>` and `secrets/`. `ANTHROPIC_API_KEY` is read from `.env.production` and passed only to the Anthropic receiver process's environment; it is never logged or shown in settings output. The dashboard's automatic local sign-in works only on loopback with `NEXT_PUBLIC_PRIVORA_LOCAL_SESSION=1`; keep it off anywhere shared.

## Outgoing integrations

Email, Slack, spoken alerts and decision logs are built from names, counts, versions, readings and providers' published wording; they never read document contents or receivers' results. Their secrets (`LIVE_SMTP_URL` credentials, `ELEVENLABS_API_KEY`, `LIVE_SLACK_*`, `LIVE_VOICE_AGENT_TOKEN`) stay in the workspace env file and are never logged or returned. Unencrypted SMTP and `http://` webhooks or collectors are accepted only for this machine.

## Known limits

This is a hackathon prototype: one worker per instance, loopback deployment, receivers that write into the instance's own database. Pages that need JavaScript to render, or whose robots.txt refuses automated reading, can't be monitored. Terms split across several pages are read one page at a time.
