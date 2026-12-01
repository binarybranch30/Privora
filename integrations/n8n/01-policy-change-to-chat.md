# 01 · Policy change → Slack, Teams or Discord

When a provider's terms change, or a change first holds work, post a message with the clause diff (before → after),
the quoted sentence, how much is held, and an **Open in Privora** button.

**Flow:** Webhook `POST /webhook/privora-chat` → Config → Compute signature → Signature valid? → Accept (200) → Format message → Post to Slack
(and, if you enable it, Post to Teams or Discord). Invalid signature → Reject (401).

## Privora
```
LIVE_EVENT_HUB=on
LIVE_WEBHOOKS=chat|https://<your-n8n>/webhook/privora-chat|policy.changed,work.held|<secret>
```

## Credentials
- **Slack bot** (n8n Slack API credential; the bot needs `chat:write` and must be in the channel).
- Teams or Discord: none; enable the disabled node and put an incoming-webhook URL in **Config → chatWebhookUrl**.

## Config
`webhookSecret` (the `LIVE_WEBHOOKS` secret), `slackChannel` (for example `#privora-alerts`), `chatWebhookUrl` (optional).

## Example message
> **CodePilot changed its terms** (version 5)
> • **AI training**: ~never used for training~ → **may be used for training**
> > We may use customer content to train and improve our models.
> Confidential work to CodePilot now waits for review. Held right now: 3.
> [Open in Privora]

## Tested
The **Format message** Code node ran in Node.js on real `policy.changed` and `work.held` events (`tests/test_n8n_pack.py`).
**Not verified** in a real n8n or against Slack, Teams or Discord.
