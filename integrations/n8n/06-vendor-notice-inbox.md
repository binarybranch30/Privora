# 06 · Vendor-notice inbox (Gmail → Privora)

Providers email before their terms change. This workflow forwards matching Gmail messages to `POST /api/notices`. Privora matches the
sender's domain to a watched provider, extracts the effective date and links with fixed patterns, re-reads the provider's configured terms
now, and previews a "new terms" page only if it is on the provider's own domain. The answer shows what matched and the preview outcome;
upcoming changes appear in `GET /api/notices/upcoming`. A notice never changes a claim, an approval or a decision.

**Flow:** Gmail Trigger (every minute, query `subject:(privacy OR terms OR "data processing" OR DPA OR subprocessor)`) → Config → Shape notice → Send to Privora.

## Privora
```
LIVE_NOTICES=on
LIVE_AUTOMATION_TOKENS=on
# Only for providers whose terms page isn't on their email domain (for example the Sandbox's local policy site):
LIVE_NOTICE_SENDERS=codepilot=codepilot.example
```
Create a token with scope `refresh`.

## Credentials
- **Gmail** (OAuth2). Outlook instead: use the Microsoft Outlook Trigger and map `from`, `subject`, `body`, `receivedDateTime`, `internetMessageId` in **Shape notice**.
- **Privora notice token**: Header Auth, `Authorization: Bearer pvt_...`.
- Without n8n, Privora can poll a mailbox itself: `LIVE_NOTICE_IMAP=imaps://user:password@imap.example.com:993/INBOX` (off by default).

## Config
`privoraUrl`.

## Tested
**Shape notice** ran in Node.js on a Gmail-shaped message, and its output was accepted by the real `POST /api/notices` (matched, effective date
read, preview `WOULD_HOLD`). **Not verified** in a real n8n or against Gmail; the Gmail Trigger's field names (`from.value[0].address`, `text`, `html`,
`messageId`) are from n8n's documentation, not from a run.
