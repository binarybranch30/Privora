"""scripts/public_gateway.py: the tunnel's only door. Four request kinds pass; everything else is 404; cookies never
cross; the Host is rewritten to the instance's loopback address."""
import importlib.util
from pathlib import Path

import httpx
import pytest

spec = importlib.util.spec_from_file_location("public_gateway", Path(__file__).parents[1] / "scripts" / "public_gateway.py")
gateway = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gateway)

seen = []


def upstream(request):
    seen.append(request)
    return httpx.Response(200, json={"ok": True}, headers={"set-cookie": "privora_session=x", "x-kept": "1"})


@pytest.fixture
def client():
    seen.clear()
    app = gateway.create_app("http://127.0.0.1:8002", transport=httpx.MockTransport(upstream))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://demo.trycloudflare.com")


@pytest.mark.parametrize("method,path", [("POST", "/mcp/"), ("POST", "/mcp"), ("GET", "/api/calendar/feed.ics?key=k"),
                                         ("POST", "/api/integrations/slack/actions"), ("POST", "/api/voice-agent/tools/why_held")])
async def test_the_four_doors_pass(client, method, path):
    async with client as http:
        reply = await http.request(method, path, headers={"Cookie": "privora_session=stolen", "Authorization": "Bearer t"})
    assert reply.status_code == 200 and "set-cookie" not in reply.headers and reply.headers["x-kept"] == "1"
    forwarded = seen[-1]
    assert forwarded.headers["host"] == "127.0.0.1:8002" and forwarded.headers["x-forwarded-host"] == "demo.trycloudflare.com"
    assert "cookie" not in forwarded.headers and forwarded.headers["authorization"] == "Bearer t"
    assert forwarded.url.path.startswith(("/mcp/", "/api/"))


@pytest.mark.parametrize("method,path", [("GET", "/api/overview"), ("POST", "/api/session"), ("GET", "/docs"),
                                         ("GET", "/api/tasks/abc"), ("GET", "/api/integrations/slack/actions"),
                                         ("POST", "/api/calendar/feed.ics"), ("POST", "/api/voice-agent/tools/../session"),
                                         ("GET", "/"), ("POST", "/api/deletion-requests/x")])
async def test_everything_else_is_404(client, method, path):
    async with client as http:
        reply = await http.request(method, path)
    assert reply.status_code == 404 and not seen


async def test_large_bodies_are_refused(client):
    async with client as http:
        reply = await http.post("/mcp/", content=b"x" * (gateway.MAX_BODY + 1))
    assert reply.status_code == 413 and not seen


def test_upstream_must_be_this_machine():
    with pytest.raises(SystemExit):
        gateway.main(["--upstream", "http://example.com:8002"])
