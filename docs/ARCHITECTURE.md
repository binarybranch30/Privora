# Architecture

```mermaid
flowchart LR
    P[HTTPS policy source] --> M[Policy monitor]
    M --> D[(PostgreSQL)]
    A[Agent] -->|MCP Streamable HTTP| G[Privora gateway]
    U[Dashboard] -->|FastAPI| API[Live API]
    API --> D
    G -->|MCP stdio, read-only| S[GitHub MCP source]
    G -->|Read current rules and write decisions| D
    G -->|MCP stdio after ALLOW| E[Analyzer]
    E -->|Write request receipt| D
```

One FastAPI process (`live_api.py`) hosts the dashboard API, the policy scheduler, the optional protected queue and the official SDK gateway. Downstream servers use distinct SDK stdio sessions and stay separate from the public MCP surface. The original Demo backend was retired on 2026-11-29; environments are now isolated by running separate Live instances.

Monitoring normalizes text, hashes it, diffs against the latest stored version, and stores version, clause evidence and status in one transaction. Any changed snapshot requires review. The deterministic engine checks resource and organization metadata, destination state, exact policy version approval, and the verified training condition. The analyzer owns its receipt records.

| Module | Responsibility |
| --- | --- |
| `db.py`, `live_models.py` | Storage models |
| `live_fetch.py` | Allowlisted, SSRF-safe HTTPS policy retrieval |
| `monitor.py`, `live_policy.py` | Normalization, versioning, diffs and clause evidence |
| `engine.py` | Deterministic decisions |
| `live_gateway.py` | MCP gateway, workflow evaluation and transfer orchestration |
| `live_queue.py` | Protected queue and rehearsal lanes |
| `live_impact.py`, `impact.py` | Blast radius |
| `mcp_common.py` | Shared MCP client helpers |
| `downstream.py` | Private analyzer receiver |

## Phase 2

Phase 2 introduced the Live instance with its own loopback endpoint and PostgreSQL database. The Live gateway exposes a bounded analyze_document operation. Live configuration is loaded directly from its own settings file. The direct adapter stores authoritative observations for enforcement and the archive importer writes historical records to a separate table. A scheduler and manual refresh share one observation path.

A confidential Live request resolves to registered GitHub resource metadata. The gateway checks the current source policy and the approved local analyzer profile under the transfer lock, then uses private stdio to call GitHub MCP and the analyzer. The Live audit joins the transfer decision with resource and policy provenance.

## Phase 3

The fictional monitored analyzer is a separate service and account scope attached to the same local analyzer transport. Phase 3 stores workflow bindings between registered resources, organization rules, and destinations. The migration backfills the existing local-analyzer binding for each registered resource and leaves prior audit rows intact. New audits carry workflow, decision origin and observed policy-change provenance.

The Live refresh stores the version, evidence, status, and transition in one transaction. The gateway and impact view use the same deterministic workflow evaluator. The blast radius evaluates configured paths on demand and looks for prior audit records at the superseded version. Historical candidate counts are independent of later resolution of the current review.
