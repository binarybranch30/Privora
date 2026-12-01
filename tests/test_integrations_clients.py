"""I11 · The Python MCP client recipe, run against a real workspace app, plus checks that the shipped configs parse."""
import importlib.util
import json
import tomllib
from pathlib import Path

import httpx

from integration_harness import TOKENS, TRAINING, stack  # noqa: F401 - fixture

ROOT = Path(__file__).resolve().parents[1]
CLIENTS = ROOT / "integrations" / "clients"


def recipe():
    spec = importlib.util.spec_from_file_location("privora_agent", CLIENTS / "python" / "privora_agent.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_python_recipe_submits_and_is_held_when_the_terms_change(stack):
    build, policies, _ = stack
    app = build()
    agent = recipe()

    def client(token):
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), headers={"Authorization": f"Bearer {token}"}, timeout=60)

    async with app.router.lifespan_context(app):
        await app.state.refresh("coder")
        queue = app.state.queue

        async def run(workflow, resource, key):
            task = agent.run("http://127.0.0.1:8002/mcp/", TOKENS["ana"], workflow, resource, http_client=client(TOKENS["ana"]),
                             client_task_id=key, wait_seconds=20)  # returns as soon as the task settles
            import asyncio
            pending = asyncio.ensure_future(task)
            while not pending.done():                     # the test's queue has no worker: process while the agent waits
                await queue.process_next()
                await asyncio.sleep(0.05)
            return pending.result()

        sent = await run("ana-review", "secret-code", "recipe-1")
        assert sent["dry_run"] == "WOULD_SEND" and sent["status"] == "DELIVERED" and sent["workflows"] == ["ana-review", "ana-public"]
        policies["coder"] = TRAINING
        await app.state.refresh("coder")
        held = await run("ana-review", "secret-code", "recipe-2")
        assert (held["dry_run"], held["status"], held["reason"], held["delivery"]) == ("WOULD_WAIT", "WAITING_POLICY", "TRAINING_ALLOWED", None)
        refused = await run("ben-triage", "ticket", "recipe-3")       # another actor's workflow
        assert "Workflow not available to this actor: call list_my_workflows" in refused["refused"]


def test_shipped_client_configs_are_well_formed():
    for path in CLIENTS.rglob("*.json"):
        json.loads(path.read_text())
    for path in CLIENTS.rglob("*.toml"):
        tomllib.loads(path.read_text())
    from privora.integrations.voice_agent import TOOLS

    folder = ROOT / "integrations" / "voice-agent"
    tools = [item["tool_config"] for item in json.loads((folder / "tools.json").read_text())["tools"]]
    # The agent gets exactly the server's read-only tools, each pointing at its own path, POST, with the secret header.
    assert sorted(tool["name"] for tool in tools) == sorted(f"privora_{name}" for name in TOOLS)
    for tool in tools:
        assert tool["type"] == "webhook" and tool["api_schema"]["method"] == "POST"
        assert tool["api_schema"]["url"].endswith("/api/voice-agent/tools/" + tool["name"].removeprefix("privora_"))
        assert "secret_id" in tool["api_schema"]["request_headers"]["Authorization"]
    agent = json.loads((folder / "agent.json").read_text())
    assert len(agent["conversation_config"]["agent"]["prompt"]["tool_ids"]) == len(tools)
    assert "privora_request_action" in agent["conversation_config"]["agent"]["prompt"]["prompt"]
