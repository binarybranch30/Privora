# DRAFT - Introducing Northstar Pulse: see every deployment, in real time

*Status: draft for review by Product Marketing. Target publish date: 9 December 2026.*
*Author: Northstar Product Marketing team*

---

Shipping software should feel like progress, not like holding your breath. Today we're excited to introduce **Northstar Pulse**, a live view of every deployment across your projects, environments and regions, built right into the Northstar dashboard.

## Why we built Pulse

Over the last year we spoke with more than two hundred engineering teams using Northstar. The same story came up again and again: deployments were fast, but understanding what was happening during a rollout meant jumping between logs, chat threads and three different monitoring tabs. When something went wrong, the first ten minutes were spent just figuring out which change was live where.

Pulse puts that answer on one screen.

## What you get

- **A live deployment timeline.** Every rollout appears the moment it starts, with progress by region and environment.
- **Health at a glance.** Error rates, latency and saturation are plotted alongside each deployment, so you can see at once whether a change made things better or worse.
- **One-click rollback.** If a release misbehaves, roll back to the last healthy version straight from the timeline.
- **Change context.** Each deployment links to the commits, pull requests and tickets that went into it.
- **Outgoing webhooks.** Send deployment events to your chat tools, incident manager or your own services, with signed payloads and automatic retries.

## Built for teams of every size

Small teams told us they wanted something that works with zero setup, so Pulse turns on automatically for every project. Larger organisations asked for control, so admins can choose which environments appear, who can trigger rollbacks, and which events are forwarded through webhooks.

## What our early users say

During the private beta, forty teams used Pulse across more than 18,000 deployments. Beta teams reported cutting the time to identify a bad release by more than half, and several told us Pulse has become the first tab they open in the morning.

## Available today

Northstar Pulse is available today on all paid plans at no extra cost. Open any project in your dashboard and select the new **Pulse** tab to get started. Webhooks are available on the Team plan and above.

We can't wait to see what you ship with it. As always, tell us what you think in the community forum - many of the features in Pulse started as ideas posted there.

*Reviewer notes: confirm beta numbers with Analytics; final screenshots pending dark-mode styling; legal to review the "more than half" claim.*
