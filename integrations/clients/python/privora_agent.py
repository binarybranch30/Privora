"""Submit one registered document through Privora with the official `mcp` Python SDK, and report what happened.

    PRIVORA_MCP_URL=http://127.0.0.1:8002/mcp/ PRIVORA_TOKEN=<actor token> \\
        uv run python integrations/clients/python/privora_agent.py <workflow_id> <resource_id>

The agent sends only IDs. Privora decides from the registry and the provider's current terms, so a confidential
document may come back WAITING_POLICY (held until the terms are acceptable or a reviewer approves them).
"""
import asyncio
import json
import os
import sys
import uuid

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

SETTLED = {"DELIVERED", "WAITING_POLICY", "BLOCKED", "EXPIRED", "INTERRUPTED", "FAILED", "CANCELLED"}


class Refused(Exception):
    """Privora refused the call; the message says what to do next."""


def structured(result):
    if result.isError:
        text = " ".join(getattr(item, "text", "") for item in result.content)
        raise Refused(text or "the tool reported an error")
    return result.structuredContent or json.loads(result.content[0].text)


async def run(url, token, workflow_id, resource_id, **options):
    """The outcome as a dict; a refusal comes back as {"refused": "<Privora's message>"} instead of an exception."""
    try:
        return await submit(url, token, workflow_id, resource_id, **options)
    except BaseException as error:  # the MCP client's task groups wrap the refusal in exception groups
        first = error
        while isinstance(first, BaseExceptionGroup) and len(first.exceptions) == 1:
            first = first.exceptions[0]
        if isinstance(first, Refused):
            return {"refused": str(first)}
        raise


async def submit(url, token, workflow_id, resource_id, *, http_client=None, client_task_id=None, wait_seconds=30):
    client = http_client or httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=60)
    async with client, streamable_http_client(url, http_client=client) as (read, write, _), ClientSession(read, write) as session:
        await session.initialize()
        workflows = structured(await session.call_tool("list_my_workflows", {}))
        check = structured(await session.call_tool("check_transfer", {"workflow_id": workflow_id, "resource_id": resource_id}))
        task = structured(await session.call_tool("submit_task", {"workflow_id": workflow_id, "resource_id": resource_id,
                                                                  "client_task_id": client_task_id or f"recipe-{uuid.uuid4().hex[:12]}"}))
        task = task.get("task", task)
        for _ in range(wait_seconds * 2):
            if task.get("status") in SETTLED:
                break
            await asyncio.sleep(0.5)
            task = structured(await session.call_tool("get_task_status", {"task_id": task["id"]}))
            task = task.get("task", task)
        return {"workflows": [item["id"] for item in workflows.get("workflows", [])], "dry_run": check.get("outcome") or check,
                "task_id": task["id"], "status": task["status"], "reason": task.get("reason"), "delivery": task.get("delivery")}


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    url, token = os.environ.get("PRIVORA_MCP_URL", "http://127.0.0.1:8002/mcp/"), os.environ.get("PRIVORA_TOKEN", "")
    if not token:
        sys.exit("Set PRIVORA_TOKEN to this agent's actor token (secrets/<workspace>-actors.env)")
    print(json.dumps(asyncio.run(run(url, token, sys.argv[1], sys.argv[2])), indent=2, default=str))


if __name__ == "__main__":
    main()
