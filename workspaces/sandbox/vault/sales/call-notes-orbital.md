# Discovery Call Notes - Orbital Logistics

**Date:** 2026-11-19
**Duration:** 55 minutes (video call)
**Northstar attendees:** Account Executive (AE), Solutions Engineer (SE), Customer Success Manager (CSM)
**Orbital attendees:** VP Engineering, Platform Lead, Procurement Manager
**Opportunity:** OPP-2026-0871 - Fleet analytics platform, approx. 120 seats

## Background

- Orbital Logistics runs a mid-size freight network across India and Southeast Asia with roughly 400 engineers.
- They deploy about 60 times a day across 14 services; current tooling is a mix of in-house scripts and an older CI vendor.
- Main pain: bad releases are detected late. Two incidents last quarter caused delayed shipment tracking for a full afternoon.
- Platform Lead estimates engineers spend 6-8 hours a week correlating deploys with alerts manually.

## Requirements discussed

- Real-time deployment timeline with per-region health (good fit for Pulse).
- SSO via their identity provider and role-based rollback permissions.
- Data must stay in India for now; EU region interesting for 2027.
- Webhooks into their incident tool and chat channels.
- Procurement needs our standard MSA plus a DPA before any pilot touches production data.

## Concerns raised

- Pricing for 120 seats vs their current spend; Procurement wants annual billing with net 45 payment.
- Worried about lock-in - asked whether data export is available on termination.
- VP Engineering asked about our auto-renewal and change-of-terms clauses; they will push back on unilateral amendments.

## Decisions

- Decision: Orbital will run a 30-day pilot on three non-critical services starting 2026-12-02.
- Agreed that success criteria are (1) time to detect a bad release under 5 minutes and (2) at least 80% of pilot engineers using Pulse weekly.
- Both sides agreed to use the Northstar standard MSA as the starting draft, with redlines from Orbital legal.

## Action items

- Action item: AE to send the draft MSA and DPA to Orbital Procurement by 2026-11-22. Owner: AE
- Action item: SE to set up the pilot workspace with SSO and the India data region. Owner: SE
- Next step: CSM to schedule a pilot kickoff with the Platform Lead for 2026-12-02. Owner: CSM
- Next step: Orbital Platform Lead to share the list of three pilot services and current alert routing. Owner: Orbital
- Follow up with Northstar Legal on whether we can remove the unilateral amendment clause for this deal. Owner: AE

## Notes for the account plan

- Champion: Platform Lead - very engaged, already tried the public SDK.
- Economic buyer: VP Engineering; Procurement controls timeline.
- Competitive: evaluating one other vendor, but they lack per-region health views.
- Expected close: end of January 2027 if pilot meets criteria.
