"""LIVE_MCP_PUBLIC_HOSTS (proposed): the MCP endpoint answers to a tunnel's host name only when it is listed, and
still needs an actor's bearer token. Without it, any non-loopback Host header is refused (DNS-rebinding protection)."""
import httpx
import pytest

from privora.live_config import LiveSettings
from tests.test_workspace import ADMIN, MCP, TOKENS, harness  # noqa: F401 - harness is a fixture

INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}}
HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


async def call(app, host, token=None):
    headers = HEADERS | {"Host": host} | ({"Authorization": f"Bearer {token}"} if token else {})
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=f"http://{host}") as http:
            return await http.post("/mcp/", json=INIT, headers=headers)


async def test_a_tunnel_host_is_refused_unless_listed(harness):
    build, _, _ = harness
    assert (await call(build(), "privora-demo.example.com", TOKENS["ana"])).status_code == 421
    assert (await call(build(), "127.0.0.1:8002", TOKENS["ana"])).status_code == 200


async def test_a_listed_tunnel_host_works_and_still_needs_a_token(harness):
    build, _, _ = harness
    app = build(settings_overrides={"mcp_public_hosts": ("privora-demo.example.com",)})
    assert (await call(app, "privora-demo.example.com", TOKENS["ana"])).status_code == 200
    app = build(settings_overrides={"mcp_public_hosts": ("privora-demo.example.com",)})
    assert (await call(app, "privora-demo.example.com")).status_code == 401
    app = build(settings_overrides={"mcp_public_hosts": ("privora-demo.example.com",)})
    assert (await call(app, "evil.example.net", TOKENS["ana"])).status_code == 421


@pytest.mark.parametrize("bad", ["https://x.example.com", "x.example.com:443", "x.example.com/mcp", "localhost"])
def test_public_hosts_must_be_plain_host_names(bad):
    settings = LiveSettings("postgresql+psycopg://privora_sandbox:x@localhost/privora_sandbox", ADMIN, MCP, frozenset(),
                            workspace="sandbox", actor_tokens=TOKENS, mcp_public_hosts=(bad,))
    with pytest.raises(ValueError, match="LIVE_MCP_PUBLIC_HOSTS"):
        settings.validate()
