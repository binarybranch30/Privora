# 03 · Audit mirror → Google Sheets

One row per Privora event: `event_id, at, workspace, type, service_id, service, version, change_id, held, released, blocked, reason, summary, link`.
Rows carry ids, counts and Privora's one-sentence summary; no document ever reaches n8n.

**Flow:** verified webhook `privora-audit` → One row per event → Append row (sheet **Privora audit**, columns mapped automatically).

## Privora
```
LIVE_WEBHOOKS=audit|https://<your-n8n>/webhook/privora-audit|*|<secret>
```
Use `*` for every event or list the decision events: `work.held,work.released,work.blocked,review.needed,review.approved,approval.withdrawn,rule.changed,policy.changed`.

## Credentials
- **Google Sheets** (OAuth2). Create a sheet named `Privora audit` with the column names above in row 1.
- Notion instead: replace *Append row* with a Notion *Database Page → Create* node mapping the same fields.

## Config
`webhookSecret`, `spreadsheetUrl`.

## Tested
**One row per event** ran in Node.js on every real event type the test produced. **Not verified** in a real n8n or against Google Sheets.
For the complete record, Privora's own `GET /api/audit/export` stays the source of truth; this is a convenience mirror (a failed append is not retried by Privora).
