# Claude Code

Connection verified on 1 December 2026 with Claude Code 2.1.303 (`claude mcp list` → `✔ Connected`; a wrong token →
`✘ Failed to connect … HTTP 401`). A full agent run was not verified on that machine (no valid CLI sign-in).

`start.cmd` prints this command for Production's `claude-code` actor. By hand, with the actor's token from
`secrets/<workspace>-actors.env`:

```bash
claude mcp add --transport http privora http://127.0.0.1:8001/mcp/ --header "Authorization: Bearer $PRIVORA_TOKEN"
```

Check it:

```bash
claude mcp list
```

Then ask, for example: *"Use the privora tools: list my workflows, dry-run sending the payment diff for review with
check_transfer, then submit it and tell me its status."* If the provider's terms don't meet the rule, the task comes back
`WAITING_POLICY` with the reason (for example `TRAINING_ALLOWED`) and resumes on its own once the terms are acceptable or
a reviewer approves them in the dashboard.

Headless (CI or scripts), with only Privora's tools allowed:

```bash
claude -p "Submit payment-diff on workflow riya-review with client_task_id ci-1 and report its status" \
  --mcp-config privora-mcp.json --strict-mcp-config \
  --allowedTools "mcp__privora__list_my_workflows,mcp__privora__check_transfer,mcp__privora__submit_task,mcp__privora__get_task_status,mcp__privora__list_my_tasks"
```

where `privora-mcp.json` reads the token from the environment, so the file holds no secret (Claude Code expands
`${VAR}` in `headers`; export `PRIVORA_TOKEN` first):

```json
{"mcpServers": {"privora": {"type": "http", "url": "http://127.0.0.1:8001/mcp/",
  "headers": {"Authorization": "Bearer ${PRIVORA_TOKEN}"}}}}
```

The same block in a project's `.mcp.json` shares the connection with everyone working in that project, each with their
own `PRIVORA_TOKEN`. Use `/mcp/` with the trailing slash.
