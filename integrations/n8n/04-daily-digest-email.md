# 04 · Daily digest email at 9:00

Every morning: how much is held now, the last 24 hours' delivered/held/blocked counts, which providers changed their terms, which versions
were approved, and announced upcoming changes from the vendor-notice inbox.

**Flow:** Schedule (cron `0 9 * * *`, n8n's timezone) → Config → `GET /api/overview` → `GET /api/changes?limit=50` → `GET /api/notices/upcoming`
(404 is fine when the inbox is off) → Compose digest → Send email.

## Privora
```
LIVE_AUTOMATION_TOKENS=on
```
Create a token with scope `read`. No webhook.

## Credentials
- **Privora read token**: Header Auth, name `Authorization`, value `Bearer pvt_...`.
- **SMTP** (n8n SMTP credential).

## Config
`privoraUrl` (for example `http://127.0.0.1:8002`), `dashboardUrl`, `to`, `from`.

## Tested
**Compose digest** ran in Node.js on real `/api/overview`, `/api/changes` and `/api/notices/upcoming` responses. **Not verified** in a real n8n,
the schedule or SMTP delivery.
