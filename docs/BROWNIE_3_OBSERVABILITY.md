# Brownie Challenge 3: observability dashboard

Privora monitors itself. Each workspace instance times every HTTP request it serves (the dashboard's API calls, AI agents' MCP calls and health checks) and the dashboard shows the result on the **Observability** page. Nothing is entered by hand, simulated or estimated in the browser.

## Where it is

1. Start the stack as usual (`./start.sh`, or `start.cmd` on Windows) and open the dashboard at http://127.0.0.1:3000.
2. In the sidebar, choose the workspace (the Sandbox, **Northstar Sandbox**, has the most traffic), then **Observability**. Direct link: http://127.0.0.1:3000/#/sandbox/observability.
3. The page refreshes every 2 seconds. Each workspace is a separate instance, so each one has its own figures.

## What it shows

| Requirement | On the page | How it's measured |
| --- | --- | --- |
| Request traffic | **Requests per minute** tile (rolling last 60 s) and the **Requests per minute** chart (one bar per minute, last 60 minutes) | Every request is counted when its response finishes |
| Error monitoring | **Failed requests** tile: count and share of requests, split into server errors (5xx) and refused requests (4xx), plus the error rate (5xx only). Red and amber in the chart | The status code the server actually sent. A crash inside the app counts as 500; a client that hangs up before an answer counts as 499 |
| Latency | **Average response time** tile with **P95**, the **Response time per minute** chart (average and P95 lines), and per-endpoint average and P95 | Server-side time from the request arriving to the last byte of the response |
| Active users and devices | **Active users and devices** tile, split into browser sessions, AI agents, automation tokens and signed-out devices | Distinct clients seen in the last 5 minutes |

Below the tiles: a table **By endpoint** (requests, 4xx, 5xx, average and P95 per route) and **Latest requests**, a live log of the last 100 requests (time, method and route, status, milliseconds, kind of client).

The **Last 5 / 15 / 60 min** switch sets the window for the failed-request, latency and endpoint figures. The requests-per-minute tile is always the last 60 seconds; the charts always show the last hour.

## Five actions for a judge

Keep the Observability page open in one tab and act in another; each action shows up within about 2 seconds.

1. **Open Overview.** The dashboard loads the overview, events and tasks: `GET /api/overview`, `GET /api/events` and `GET /api/tasks` rise in the endpoint table and the log, and your browser counts as an active browser session.
2. **Open a service in Services** (for example CodePilot). `GET /api/services/{service_id}` appears. The ID is shown as a placeholder, never the actual value.
3. **Press "Start the team"** on the Sandbox overview. `POST /api/workload/session` appears, then the eight fictional employees' agents start submitting work over `POST /mcp/`. Requests per minute climb, and each employee's agent counts once under **Active users and devices**, because each one has its own token.
4. **Edit a service's terms on the Policy Sandbox site so work is held, then approve it in Review queue** (or Policy changes). The approval is `POST /api/services/{service_id}/review` in the log. Reading the policy site is Privora's own outgoing request, so it isn't counted here; the held work and the approval are.
5. **Cause an error:** open http://127.0.0.1:3000/api/ws/sandbox/tasks/does-not-exist in a new tab. The server answers 404 (or 401 when that tab isn't signed in) and **Failed requests** goes up by one, with `GET /api/tasks/{task_id}` and an amber status in the log. A judge can't cause a server error (5xx) on purpose. The automated tests do, to check that those are counted as errors.

## Privacy and limits

- **What isn't stored:** paths with IDs filled in, query strings, request or response bodies, cookies and tokens.
- **The anonymous client key:** an HMAC-SHA-256 of the session cookie, bearer token or client address under a random key made at start-up, cut to 16 characters. The log shows only its first 6. It's used only to count distinct clients; it can't be turned back into a credential or used to sign in.
- **Figures are in memory:** they start at zero whenever the instance restarts. Latency percentiles use at most 5,000 samples per minute (1,000 per endpoint per minute), sampled at random beyond that. Counts are always exact.
- **Polling of this page:** requests to `/api/observability` are left out of traffic, errors and latency, and the page shows how many were left out. They still mark the viewer as active.
- **Who can see it:** reading the page needs the workspace's admin session or a read-scoped automation token, like every other dashboard read.
