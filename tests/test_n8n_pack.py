"""I3 n8n pack: the workflow files are well-formed n8n JSON, carry no secrets, call real Privora routes, and
their HTTP side and Code nodes work against real Privora events. No n8n instance is involved: the Code
nodes' JavaScript runs in Node.js with a small stand-in for n8n's Code-node API (tests/n8n_code_runner.mjs)."""
import json
import re
import shutil
import subprocess
import threading
from pathlib import Path

import httpx
import pytest

from privora.events import EventHub, Webhook, verify
from tests.integration_support import (CODER_URL, HOOK_SECRET, MUTATE, SAFE, TRAINING, drain, running,
                                       workspace)  # noqa: F401  (fixture)

PACK = Path("integrations/n8n")
WORKFLOWS = sorted(PACK.glob("*.json"))
RUNNER = Path("tests/n8n_code_runner.mjs")
NODE = shutil.which("node")
TRIGGERS = {"n8n-nodes-base.webhook", "n8n-nodes-base.scheduleTrigger", "n8n-nodes-base.gmailTrigger",
            "@n8n/n8n-nodes-langchain.chatTrigger"}
CONNECTION_TYPES = {"main", "ai_languageModel", "ai_tool", "ai_memory"}
needs_node = pytest.mark.skipif(NODE is None, reason="Node.js is needed to run the workflows' Code nodes")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def by_name(flow):
    return {node["name"]: node for node in flow["nodes"]}


def test_the_pack_has_the_seven_workflows():
    assert [path.stem for path in WORKFLOWS] == [
        "01-policy-change-to-chat", "02-review-ticket", "03-audit-mirror-sheets", "04-daily-digest-email",
        "05-escalation", "06-vendor-notice-inbox", "07-ai-agent-through-privora"]
    for path in WORKFLOWS:
        readme = path.with_suffix(".md")
        assert readme.is_file(), readme
        text = readme.read_text(encoding="utf-8")
        assert "Credentials" in text and "Not verified" in text, readme
    assert (PACK / "README.md").is_file()


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.stem)
def test_each_workflow_is_well_formed_n8n_json(path):
    flow = load(path)
    assert set(flow) >= {"name", "nodes", "connections", "settings"} and flow["name"].startswith("Privora · ")
    assert flow.get("active") is False                     # imported switched off, until credentials are set
    names, ids = [node["name"] for node in flow["nodes"]], [node["id"] for node in flow["nodes"]]
    assert len(names) == len(set(names)) and len(ids) == len(set(ids))
    for node in flow["nodes"]:
        assert set(node) >= {"parameters", "id", "name", "type", "typeVersion", "position"}, node["name"]
        assert re.fullmatch(r"(n8n-nodes-base|@n8n/n8n-nodes-langchain)\.[A-Za-z0-9]+", node["type"]), node["type"]
        assert isinstance(node["typeVersion"], (int, float)) and node["typeVersion"] >= 1
        assert isinstance(node["parameters"], dict)
        assert len(node["position"]) == 2 and all(isinstance(v, (int, float)) for v in node["position"])
        for credential in (node.get("credentials") or {}).values():
            assert credential["id"] == "" and credential["name"], node["name"]   # chosen by the user after import
    triggers = [node for node in flow["nodes"] if node["type"] in TRIGGERS]
    assert len(triggers) == 1

    reached, edges = {triggers[0]["name"]}, []
    for source, outputs in flow["connections"].items():
        assert source in names, source
        for kind, branches in outputs.items():
            assert kind in CONNECTION_TYPES
            for branch in branches:
                for target in branch:
                    assert target["node"] in names and target["type"] == kind and target["index"] == 0
                    edges.append((source, target["node"], kind))
    # Every node is reachable from the trigger, or (AI sub-nodes) feeds a node that is.
    changed = True
    while changed:
        changed = False
        for source, target, kind in edges:
            if kind == "main" and source in reached and target not in reached:
                reached.add(target)
                changed = True
            if kind != "main" and target in reached and source not in reached:
                reached.add(source)
                changed = True
    assert reached == set(names), set(names) - reached

    nodes = by_name(flow)
    if triggers[0]["type"] == "n8n-nodes-base.webhook":
        hook = triggers[0]["parameters"]
        assert hook["httpMethod"] == "POST" and hook["responseMode"] == "responseNode"
        assert nodes["Compute signature"]["parameters"]["value"] == "={{ JSON.stringify($json.body) }}"
        condition = nodes["Signature valid?"]["parameters"]["conditions"]["conditions"][0]
        assert "x-privora-signature" in condition["leftValue"] and condition["rightValue"].startswith("=sha256=")
        assert nodes["Reject"]["parameters"]["options"]["responseCode"] == 401


def test_workflows_hold_no_secrets_and_call_real_routes():
    from privora.app import create_app  # noqa: F401  (routes are read from a built app below)
    paths = set()
    for path in WORKFLOWS:
        text = path.read_text(encoding="utf-8")
        for pattern in (r"pvt_[A-Za-z0-9_-]{10,}", r"sk-ant-", r"whsec[-_][A-Za-z0-9]{8,}", r"Bearer\s+[A-Za-z0-9]",
                        r"xox[abp]-", r"-token-for-tests"):
            assert not re.search(pattern, text), (path.name, pattern)
        paths |= set(re.findall(r"(/api/[a-z/_-]+)", text))
    assert paths == {"/api/overview", "/api/changes", "/api/notices/upcoming", "/api/notices"}


def test_documented_routes_exist(workspace):
    build, *_ = workspace
    app = build(notices=True)
    routes = set(app.openapi()["paths"])                 # included routers are nested in FastAPI's route list
    missing = {"/api/overview", "/api/changes", "/api/notices/upcoming", "/api/notices"} - routes
    assert not missing, missing


# ------------------------------------------------------------------ the HTTP side, over a real socket
def test_signed_events_reach_a_verifying_receiver_over_http(tmp_path):
    import asyncio
    import importlib.util

    spec = importlib.util.spec_from_file_location("verify_receiver", PACK / "verify_receiver.py")
    receiver_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(receiver_module)
    server = receiver_module.Receiver(("127.0.0.1", 0), HOOK_SECRET, str(tmp_path / "events.jsonl"))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/hook"

    async def scenario():
        good = EventHub(workspace="sandbox", dashboard_url="http://127.0.0.1:3000", backoff=(0, 0),
                        webhooks=(Webhook("local", url, frozenset({"*"}), HOOK_SECRET),))
        bad = EventHub(workspace="sandbox", backoff=(0, 0),
                       webhooks=(Webhook("local", url, frozenset({"*"}), "a-different-secret-0000"),))
        await good.start()
        good.publish("policy.changed", {"service": {"id": "codepilot", "name": "CodePilot"}, "text": "Terms changed — “quoted” ✓"})
        await good.drain()
        delivered = await good.send_test("local")
        replay = await good.deliver(good.webhooks["local"], good.recent[0])       # the same event id again
        await good.stop()
        await bad.start()
        refused = await bad.send_test("local")
        await bad.stop()
        return delivered, replay, refused

    try:
        delivered, replay, refused = asyncio.run(scenario())
    finally:
        server.shutdown()
    assert delivered == {"delivered": True, "status": 200, "error": None, "attempts": 1}
    assert replay["delivered"] is True
    assert refused == {"delivered": False, "status": 401, "error": "HTTP 401", "attempts": 1}   # 4xx: never retried
    assert [event["type"] for event in server.events] == ["policy.changed", "test"]
    assert server.rejected == 1
    logged = [json.loads(line) for line in (tmp_path / "events.jsonl").read_text().splitlines()]
    assert [event["id"] for event in logged] == [event["id"] for event in server.events]


# ------------------------------------------------------------------ Code nodes against real events
def run_code(code, input_items=(), nodes=None, static=None):
    spec = {"code": code, "input": list(input_items), "nodes": nodes or {}, "static": static or {}}
    result = subprocess.run([NODE, str(RUNNER)], input=json.dumps(spec), capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def code_of(slug, node):
    return by_name(load(PACK / f"{slug}.json"))[node]["parameters"]["jsCode"]


def webhook_item(request):
    return {"json": {"headers": {key.lower(): value for key, value in request.headers.items()},
                     "body": json.loads(request.content), "query": {}, "params": {}}}


@needs_node
async def test_code_nodes_turn_real_privora_events_into_messages(workspace):
    build, pages, hooks, db_factory = workspace
    app = build(event_hub=True, automation_tokens=True, notices=True,
                webhooks=f"n8n|https://n8n.example/webhook/privora|*|{HOOK_SECRET}")
    async with running(app) as http:
        await app.state.refresh("coder")
        await app.state.refresh("helpdesk")
        pages.text[CODER_URL] = TRAINING
        await app.state.refresh("coder")
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(app)
        pages.text[CODER_URL] = SAFE
        await app.state.refresh("coder")
        await drain(app)
        await drain(app)
        overview = (await http.get("/api/overview")).json()
        changes = (await http.get("/api/changes?limit=50")).json()
        upcoming = (await http.get("/api/notices/upcoming")).json()
        token = (await http.post("/api/tokens", json={"name": "n8n notices", "scopes": ["refresh"]}, headers=MUTATE)).json()["token"]

        # The n8n signature check (HMAC of JSON.stringify(parsed body)) accepts every real delivery.
        bodies = [request.content.decode() for request in hooks.requests]
        check = subprocess.run([NODE, "-e", """
const crypto = require('node:crypto');
const [secret, ...rest] = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(rest.map(raw => 'sha256=' + crypto.createHmac('sha256', secret).update(JSON.stringify(JSON.parse(raw))).digest('hex'))));
"""], input=json.dumps([HOOK_SECRET, *bodies]), capture_output=True, text=True, timeout=30)
        assert check.returncode == 0, check.stderr
        assert json.loads(check.stdout) == [request.headers["x-privora-signature"] for request in hooks.requests]
        assert all(verify(HOOK_SECRET, request.content, request.headers["x-privora-signature"]) for request in hooks.requests)

        items = {}
        for request in hooks.requests:                       # the first event of each type
            items.setdefault(request.headers["x-privora-event"], webhook_item(request))
        assert {"policy.changed", "work.held", "review.needed", "review.approved", "work.released"} <= set(items)

        # 01: the chat message has the clause diff, the quote and the button.
        message = run_code(code_of("01-policy-change-to-chat", "Format message"), [items["policy.changed"]])["output"][0]["json"]
        assert "*Coder changed its terms*" in message["text"] and "AI training" in message["text"] and "> We may use" in message["text"]
        assert message["blocks"][1]["elements"][0]["url"].startswith("https://privora.example/#/sandbox/changes/")
        held = run_code(code_of("01-policy-change-to-chat", "Format message"), [items["work.held"]])["output"][0]["json"]
        assert "holding 1 confidential task for Coder" in held["text"]

        # 02: review.needed opens a ticket once; review.approved closes it and forgets it.
        plan = code_of("02-review-ticket", "Plan")
        first = run_code(plan, [items["review.needed"]])
        assert first["output"][0]["json"]["action"] == "create" and "Review Coder's terms" in first["output"][0]["json"]["title"]
        remembered = run_code(code_of("02-review-ticket", "Remember ticket"), [{"json": {"id": "LIN-42"}}],
                              nodes={"Create?": first["output"]}, static=first["static"])
        assert remembered["static"]["open"] == {"coder": "LIN-42"}
        again = run_code(plan, [items["review.needed"]], static=remembered["static"])
        assert again["output"][0]["json"]["action"] == "skip"
        close = run_code(plan, [items["review.approved"]], static=remembered["static"])
        assert close["output"][0]["json"] == {"action": "close", "serviceId": "coder", "issueId": "LIN-42"}
        forgot = run_code(code_of("02-review-ticket", "Forget ticket"), [{"json": {"id": "LIN-42"}}],
                          nodes={"Plan": close["output"]}, static=close["static"])
        assert forgot["static"]["open"] == {}

        # 03: one audit row per event, no body text.
        rows = run_code(code_of("03-audit-mirror-sheets", "One row per event"), list(items.values()))["output"]
        assert {row["json"]["type"] for row in rows} == set(items)
        released = next(row["json"] for row in rows if row["json"]["type"] == "work.released")
        assert released["service_id"] == "coder" and released["released"] == 1

        # 04: the digest from the real dashboard API responses.
        config = [{"json": {"privoraUrl": "http://127.0.0.1:8002", "dashboardUrl": "https://privora.example",
                            "to": "team@example.com", "from": "privora@example.com"}}]
        digest = run_code(code_of("04-daily-digest-email", "Compose digest"), [], nodes={
            "Get overview": [{"json": overview}], "Get changes": [{"json": item} for item in changes],
            "Get upcoming notices": [{"json": upcoming}], "Config": config})["output"][0]["json"]
        assert digest["subject"].startswith("Privora: 0 held, 2 change(s) in 24 h")
        assert "Coder</b> version 2" in digest["html"] and "Coder</b> version 3" in digest["html"]

        # 05: an incident for blocked work.
        blocked = app.state.integrations.hub.envelope("work.blocked", {
            "provider": {"id": "coder", "name": "Coder"}, "reason": "DESTINATION_DISABLED", "blocked": 2,
            "text": "Privora blocked 2 tasks for Coder (DESTINATION_DISABLED)."})
        incident = run_code(code_of("05-escalation", "Describe incident"), [{"json": {"body": blocked}}],
                            nodes={"Privora event": [{"json": {"body": blocked}}]})["output"][0]["json"]
        assert incident["title"] == "Privora blocked 2 task(s) for Coder"

        # 06: a Gmail message shaped as a notice is accepted by the real /api/notices with a refresh token.
        pages.text["https://coder.example/legal/privacy-2027"] = TRAINING
        gmail = {"json": {"from": {"value": [{"address": "legal@coder.example", "name": "Coder Legal"}], "text": "Coder Legal <legal@coder.example>"},
                          "subject": "We're updating our privacy policy", "date": "2026-12-01T09:00:00Z", "messageId": "<n1@coder.example>",
                          "text": "Our new terms take effect on January 1, 2027. Read them at https://coder.example/legal/privacy-2027 .",
                          "html": ""}}
        notice = run_code(code_of("06-vendor-notice-inbox", "Shape notice"), [gmail])["output"][0]["json"]["notice"]
        assert notice["sender"] == "legal@coder.example" and notice["message_id"] == "<n1@coder.example>"
        posted = await http.post("/api/notices", json=notice, headers={"Authorization": f"Bearer {token}", "Cookie": ""})
        assert posted.status_code == 200, posted.text
        assert posted.json()["status"] == "MATCHED" and posted.json()["effective_date"] == "2027-01-01"
        assert posted.json()["preview"]["outcome"] == "WOULD_HOLD"
