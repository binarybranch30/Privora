# Working agreement for coding agents

Read `README.md`, `docs/ARCHITECTURE.md`, `docs/ARCHITECTURE_DECISIONS.md` and `docs/SECURITY_MODEL.md` before changing behavior.

## Governance

- Significant architecture, database schema, security-boundary and dependency changes need explicit approval from the product owner first. Record approved decisions in `docs/ARCHITECTURE_DECISIONS.md`.
- Never push, merge or rewrite history without permission.
- Commits use the human author's Git identity only. Do not add AI co-author trailers.
- Do not fabricate tests, screenshots, integrations, verification results or completion claims. State what was actually run.

## Security boundaries to preserve

- Authorization is deterministic. LLM output is untrusted evidence and must never grant a transfer.
- Classification, source path, commit and destination come from trusted registered metadata, never from the MCP client.
- Provider approvals are independent per service and tied to an exact observed policy version.
- Each environment is a separate Live instance with its own database, role and credentials. Never share authorization state or audit between them.
- Delivery UI must be driven by persisted receiver receipts, not frontend timers or counters.
- The loopback presentation login shortcut stays limited to local synthetic rehearsals.

## Checks before handing work back

```powershell
.\.venv\Scripts\python.exe -m pytest -q
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend run build
```

Keep fixtures synthetic, and keep secrets in the ignored `.env.<workspace>` files and `secrets/`. Record what was actually run in `docs/VERIFICATION.md`.
