"""Northstar workload generator: the fictional employees, acting as ordinary MCP clients.

It submits real tasks through the protected gateway with each employee's own credential,
at the rate set by the dashboard's "Start Privora" session. It has no special access:
anything it does, a real agent with the same credential could do.

    python -m privora.workload --url http://127.0.0.1:8002/mcp/ --tokens secrets/sandbox-actors.env
"""
import argparse
import asyncio
import logging
import random
import time
import uuid
from pathlib import Path

import httpx
from dotenv import dotenv_values
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

LOG = logging.getLogger("privora.workload")
NAMESPACE = uuid.UUID("7d0b3f5e-6a8a-4a52-9a49-9c3e0e1f6a10")


async def call(url, token, tool, arguments=None):
    async with httpx.AsyncClient(headers={"Authorization": "Bearer " + token}, timeout=30, trust_env=False) as client:
        async with streamable_http_client(url, http_client=client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(tool, arguments or {})
    if result.isError or result.structuredContent is None:
        text = " ".join(getattr(item, "text", "") for item in result.content)
        raise RuntimeError(f"{tool} failed: {text[:200]}")
    return result.structuredContent


async def run(url, tokens, *, poll=2.0, seed=None):
    rng = random.Random(seed)
    catalogue = {}
    by_provider = {}
    for actor, token in tokens.items():
        listed = await call(url, token, "list_my_workflows")
        choices = [(workflow["id"], resource["id"]) for workflow in listed["workflows"] for resource in workflow["resources"]]
        if choices:
            catalogue[actor] = choices
        for workflow in listed["workflows"]:
            for resource in workflow["resources"]:
                by_provider.setdefault(workflow["provider"], []).append((actor, workflow["id"], resource["id"]))
    if not catalogue:
        raise SystemExit("No actor has any workflow. Check the registry and the token file.")
    LOG.info("Ready: %s actors, %s document routes", len(catalogue), sum(len(v) for v in catalogue.values()))
    any_token = tokens[next(iter(catalogue))]
    session_id, next_at = None, 0.0
    while True:
        try:
            session = await call(url, any_token, "get_workload_session")
        except Exception as error:  # noqa: BLE001 - keep trying while the gateway restarts
            LOG.warning("Gateway unavailable (%s)", error)
            await asyncio.sleep(poll)
            continue
        if not session["active"]:
            if session_id:
                LOG.info("Workload session stopped")
            session_id = None
            await asyncio.sleep(poll)
            continue
        if session["session_id"] != session_id:
            session_id = session["session_id"]
            next_at = time.monotonic()
            LOG.info("Workload session %s started at %s tasks per minute", session_id, session["rate_per_min"])
        interval = 60 / max(1, session["rate_per_min"])
        deadline = time.monotonic() + poll
        while time.monotonic() < deadline:
            if time.monotonic() >= next_at:
                # Spread work evenly across services so every provider stays visibly busy.
                actor, workflow_id, resource_id = rng.choice(by_provider[rng.choice(sorted(by_provider))])
                client_task_id = str(uuid.uuid5(NAMESPACE, f"{session_id}:{actor}:{time.time_ns()}"))
                try:
                    task = await call(url, tokens[actor], "submit_task", {
                        "workflow_id": workflow_id, "resource_id": resource_id, "client_task_id": client_task_id})
                    LOG.info("%-6s %-20s %-22s -> %s", actor, workflow_id, resource_id, task["status"])
                except Exception as error:  # noqa: BLE001
                    LOG.warning("Submit failed for %s (%s)", actor, error)
                next_at += interval * rng.uniform(0.6, 1.4)
                if next_at < time.monotonic() - interval:
                    next_at = time.monotonic()
            await asyncio.sleep(0.1)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--url", default="http://127.0.0.1:8002/mcp/")
    parser.add_argument("--tokens", required=True, help="File with one actor_id=token line per employee")
    parser.add_argument("--seed", type=int)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    tokens = {key: value for key, value in dotenv_values(Path(args.tokens), interpolate=False).items() if value}
    asyncio.run(run(args.url, tokens, seed=args.seed))


if __name__ == "__main__":
    main()
