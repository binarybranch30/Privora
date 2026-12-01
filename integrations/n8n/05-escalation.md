# 05 · Escalation → PagerDuty (or SMS)

`work.blocked` pages at once. `work.held` waits 10 minutes, asks Privora how much is held, and pages if it is more than 20
(the **heldThreshold** in Config).

**Flow:** verified webhook `privora-escalation` → Blocked? → yes: Describe incident → PagerDuty incident (and SMS via Twilio, disabled by default);
no: Wait 10 minutes → `GET /api/overview` → Still over the threshold? → Describe incident → …

## Privora
```
LIVE_WEBHOOKS=oncall|https://<your-n8n>/webhook/privora-escalation|work.blocked,work.held|<secret>
LIVE_AUTOMATION_TOKENS=on
```
Plus a `read` token for the re-check.

## Credentials
- **PagerDuty** (API token), or enable **SMS via Twilio** with a Twilio credential.
- **Privora read token** (Header Auth).

## Config
`webhookSecret`, `privoraUrl`, `heldThreshold`, `pagerDutyServiceId`, `pagerDutyFrom`, `smsFrom`, `smsTo`. Opsgenie: swap the PagerDuty node for n8n's Opsgenie node with the same title and details.

## Tested
**Describe incident** ran in Node.js on a `work.blocked` envelope built by Privora's hub. **Not verified** in a real n8n, the Wait node, PagerDuty or Twilio.
`work.held` is published once per policy change, so one change starts at most one 10-minute check.
