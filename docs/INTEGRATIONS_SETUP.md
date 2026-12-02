# Turning on the integrations

All thirteen approved features are on in `master`. Some only do something once they have an account or a key. This guide says what to get, where to get it, and which line to add.

## Before you start

1. Run `./start.sh` once (`start.cmd` on Windows). The first start creates `.env.sandbox` in the repository root with this machine's own secrets and the feature switches.
2. Every key below goes in **`.env.sandbox`**, one `NAME=value` per line. Use `.env.production` for the production workspace.
3. **Never commit `.env.*` or anything in `secrets/`.** Git ignores them already. Don't paste keys into chats, issues or pull requests either.
4. After changing the file, restart with `./stop.sh` then `./start.sh`.
5. Check the result on the dashboard's **Integrations** section, which shows what's set up and can send a test event.

## Part 1: Privora's own features

### 1. Anthropic: suggested readings of unclear terms

When a provider's terms are unclear on a topic, Claude suggests a reading with the quoted sentence. It's a suggestion only; it never decides anything.

- Go to console.anthropic.com → **API Keys** → **Create key**, then add a few dollars of credit under **Billing**.
- Add:
  ```
  ANTHROPIC_API_KEY=sk-ant-...
  ```
- `reading_suggestions = true` is already set in both `workspaces/*.toml` files.

### 2. Email: alerts, digests and review requests

- Gmail works. Turn on 2-step verification for the account, then create an **app password** at myaccount.google.com/apppasswords (16 letters).
- Add the lines below. In the URL, write the `@` of the address as `%40`, and percent-encode any special characters in the password.
  ```
  LIVE_SMTP_URL=smtps://yourname%40gmail.com:apppassword@smtp.gmail.com:465
  LIVE_EMAIL_FROM=yourname@gmail.com
  LIVE_EMAIL_TO=privacy-owners@example.com
  ```
- Optional settings:
  - `LIVE_EMAIL_PEOPLE=riya=riya@example.com,ben=ben@example.com` sends each person their own held work.
  - `LIVE_EMAIL_SCHEDULE=on` sends a daily digest at `LIVE_EMAIL_DIGEST_HOUR` (default 9).

### 3. Vendor-notice inbox: "we're changing our terms" emails

Privora reads a mailbox. A notice from a known sender triggers a re-read of that provider's terms and a preview of the upcoming change. Use a separate mailbox for this; Gmail app passwords also work over IMAP.

```
LIVE_NOTICE_IMAP=imaps://inbox%40gmail.com:apppassword@imap.gmail.com:993/INBOX
LIVE_NOTICE_SENDERS=codepilot=codepilot.example;docmind=docmind.example
```

`LIVE_NOTICE_SENDERS` lists which domains may speak for which service: `service=domain,domain;...`. Notices can also be posted without a mailbox, through `POST /api/notices` with an automation token that has the `refresh` scope.

### 4. Slack: alerts with buttons

- Go to api.slack.com/apps → **Create New App** → **From scratch** → choose the workspace.
- **Incoming Webhooks:** turn it on → **Add New Webhook** → pick a channel (for example `#privora-alerts`) → copy the URL.
- **Basic Information:** copy the **Signing Secret**.
- Add:
  ```
  LIVE_SLACK_WEBHOOK=https://hooks.slack.com/services/...
  LIVE_SLACK_SIGNING_SECRET=...
  ```
- **Or post as the app's bot instead of a webhook.** Under **OAuth & Permissions**:
  1. Add the bot scope `chat:write` (and `chat:write.public` to post in a public channel without inviting the bot).
  2. Install the app, then copy the **Bot User OAuth Token** (`xoxb-…`).
  3. Invite the bot to the channel: `/invite @<your app>`.
  4. Add:
     ```
     LIVE_SLACK_BOT_TOKEN=xoxb-...
     LIVE_SLACK_CHANNEL=#privora-alerts
     ```
  When both are set, Privora uses the bot. The app-level token (`xapp-…`) isn't used.
- Messages work straight away. The buttons ("Open in Privora", "Keep held", "Request approval") need Slack to reach this machine. See [the public address](#6-a-public-address-for-slack-buttons-and-the-voice-agent), then set **Interactivity & Shortcuts → Request URL** to `https://<public-address>/api/integrations/slack/actions`.
- Approving a change from Slack is impossible on purpose: the buttons link to the dashboard, which needs a sign-in and evidence.

### 5. ElevenLabs: spoken alerts and the "Ask Privora" voice agent

- Sign up at elevenlabs.io (the free tier works), then **Profile → API Keys** → create a key with text-to-speech and Agents access.
- Add the key below. `ELEVENLABS_VOICE_ID` and `ELEVENLABS_MODEL` have defaults.
  ```
  ELEVENLABS_API_KEY=...
  ```
- Spoken alerts work straight away.
- **Voice agent:** `LIVE_VOICE_AGENT_TOKEN` is already generated in `.env.sandbox` by the first start. Setting up the agent:
  - Create it from `integrations/voice-agent/agent.json` and `tools.json`, following `integrations/voice-agent/README.md`.
  - ElevenLabs calls `https://<public-address>/api/voice-agent/tools/<tool>` with the header `Authorization: Bearer <LIVE_VOICE_AGENT_TOKEN>`. Store that header value as an ElevenLabs secret.
  - The tools only read. Every attempt to approve or cancel is refused.

### 6. A public address for Slack buttons and the voice agent

Slack's and ElevenLabs' servers have to reach the Sandbox instance, which listens on `127.0.0.1:8002`. A Cloudflare tunnel is the simplest way:

```bash
brew install cloudflared
```

```bash
cloudflared tunnel --url http://127.0.0.1:8002
```

It prints an `https://….trycloudflare.com` address; that's the `<public-address>` above. A quick tunnel gets a new address every time it starts, so a stable setup needs a named tunnel on a Cloudflare account. Expose only the Sandbox port, never the dashboard (3000).

## Part 2: The n8n workflow pack (`integrations/n8n/`)

n8n can run on this machine with no account:

```bash
npx n8n
```

Open `http://localhost:5678`, then import each `integrations/n8n/0*.json`. Each workflow's `.md` file next to it says exactly which `LIVE_WEBHOOKS` line and credentials it needs.

### Webhooks into n8n

`LIVE_WEBHOOKS` lists where Privora sends signed events. Separate entries with `;`, and use a long random secret for each. The same secret goes in the workflow's **Config** node.

```
LIVE_WEBHOOKS=chat|http://localhost:5678/webhook/privora-chat|policy.changed,work.held|<secret>;tickets|http://localhost:5678/webhook/privora-tickets|review.needed,review.approved|<secret>
```

### Tokens for n8n to call Privora

Create these in the dashboard's **Integrations** section, under **Automation tokens** → **Create token**. Each token is shown once.

| Scope | Lets n8n |
|---|---|
| `read` | Read status (digest and escalation workflows) |
| `refresh` | Post vendor notices |
| `review:request` | Ask for a review |
| `tasks:cancel` | Cancel tasks |

No scope can approve terms or change the rule.

### What each workflow needs

| Workflow | Needs | Effort |
|---|---|---|
| 01 Policy change → Slack, Teams or Discord | Slack **bot token** with `chat:write` (same Slack app → OAuth & Permissions); invite the bot to the channel | Easy |
| 02 Review needed → Linear ticket | Linear API key (Linear → Settings → API) | Easy |
| 03 Audit → Google Sheets | Google Cloud OAuth client, and a sheet named `Privora audit` | About 20 min |
| 04 Daily digest email | SMTP login (the Gmail app password above) and a `read` token | Easy |
| 05 Escalation → PagerDuty or SMS | PagerDuty API token, or Twilio; plus a `read` token | Medium |
| 06 Vendor notices from Gmail | Gmail OAuth (the same Google client as 03) and a `refresh` token. Part 1's IMAP inbox does the same job without n8n. | Optional |
| 07 AI agent governed by Privora | Anthropic key, and an **actor** token from `secrets/sandbox-actors.env` (automation tokens are refused on `/mcp/`) | Easy |

## Checking it works

- **Dashboard → Integrations:** shows what's set up. **Send test event** fires a test, and the **Delivery log** shows each webhook's result.
- **Slack and email:** change a provider's terms on the Policy Sandbox site (`https://127.0.0.1:8450`, passcode in `secrets/policy-site.env`). A message or email should arrive within a few seconds.
- Record what you ran in `docs/VERIFICATION.md`, including anything that didn't work.
