# 02 · Review needed → Linear (or Jira) ticket, closed on approval

`review.needed` (a new version that needs a person, or a `review:request` from an automation) opens one issue per service;
`review.approved` (a reviewer's approval, or terms that meet the rule again) moves it to your done state. The open issue per
service is kept in the workflow's static data, so a second `review.needed` for the same service doesn't open a duplicate.

**Flow:** verified webhook `privora-tickets` → Plan → Create? → Create Linear issue → Remember ticket; Close? → Close Linear issue → Forget ticket.

## Privora
```
LIVE_WEBHOOKS=tickets|https://<your-n8n>/webhook/privora-tickets|review.needed,review.approved|<secret>
```

## Credentials
- **Linear** (Linear API credential).
- Jira instead: replace the two Linear nodes with Jira Software nodes (*Issue → Create* with your project and issue type; *Issue → Update*
  or a transition to Done). Plan, Remember and Forget stay as they are; Remember stores whatever id the create node returns.

## Config
`webhookSecret`, `linearTeamId`, `linearDoneStateId` (Linear → Settings → Teams → Workflow → copy the state id).

## Tested
**Plan**, **Remember ticket** and **Forget ticket** ran in Node.js on real events, including the duplicate guard and the close path.
**Not verified** in a real n8n or against Linear or Jira. Static data persists only for activated (production) executions in n8n.
