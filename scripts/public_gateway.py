"""The only door a public tunnel opens onto a workspace instance.

A tunnel (cloudflared, ngrok) points here instead of at the instance, and this forwards exactly four kinds of request:

    POST/GET/DELETE /mcp/                     MCP for cloud clients (claude.ai connectors, OpenAI); bearer token
    GET  /api/calendar/feed.ics?key=...       calendar subscription (Google Calendar); LIVE_CALENDAR_TOKEN
    POST /api/integrations/slack/actions      Slack button callbacks; Slack's signature
    POST /api/voice-agent/tools/<tool>        ElevenLabs "Ask Privora" tools; LIVE_VOICE_AGENT_TOKEN

Everything else (the dashboard API, sign-in, docs) is 404 here. Cookies are dropped, so no dashboard session can ride
through. Each forwarded request still needs its own credential at the instance. The Host header is rewritten to the
instance's loopback address, so the MCP library's DNS-rebinding check passes without LIVE_MCP_PUBLIC_HOSTS; the public
host goes along as X-Forwarded-Host.

    uv run python scripts/public_gateway.py --upstream http://127.0.0.1:8002 --port 8470
    cloudflared tunnel --url http://127.0.0.1:8470
"""
import argparse
import logging
import re

import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

LOG = logging.getLogger("privora.public_gateway")
MAX_BODY = 1_000_000
ALLOWED = (
    (re.compile(r"^/mcp/?$"), {"GET", "POST", "DELETE"}),
    (re.compile(r"^/api/calendar/feed\.ics$"), {"GET"}),
    (re.compile(r"^/api/integrations/slack/actions$"), {"POST"}),
    (re.compile(r"^/api/voice-agent/tools/[a-z_]{1,40}$"), {"POST"}),
)
# Hop-by-hop and identity headers that must not cross: the instance sees only what the credential check needs.
DROP_REQUEST = {"host", "cookie", "connection", "keep-alive", "transfer-encoding", "upgrade", "content-length",
                "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip", "forwarded",
                "x-privora-live", "x-privora-local-session"}
DROP_RESPONSE = {"set-cookie", "connection", "keep-alive", "transfer-encoding", "content-length", "content-encoding"}


def allowed(path, method):
    return any(pattern.match(path) and method in methods for pattern, methods in ALLOWED)


def create_app(upstream, transport=None):
    upstream = upstream.rstrip("/")
    upstream_host = httpx.URL(upstream).netloc.decode()

    async def forward(request: Request):
        path = request.url.path
        if not allowed(path, request.method):
            return JSONResponse({"detail": "Not found"}, status_code=404)
        body = await request.body()
        if len(body) > MAX_BODY:
            return JSONResponse({"detail": "Request too large"}, status_code=413)
        headers = {key: value for key, value in request.headers.items() if key.lower() not in DROP_REQUEST}
        headers["host"] = upstream_host
        headers["x-forwarded-host"] = request.headers.get("host", "")
        headers["x-forwarded-proto"] = "https"
        target = upstream + (path if path != "/mcp" else "/mcp/")
        async with httpx.AsyncClient(transport=transport, timeout=60, follow_redirects=False, trust_env=False) as client:
            try:
                reply = await client.request(request.method, target, params=request.query_params, content=body,
                                             headers=headers)
            except httpx.HTTPError as error:
                LOG.warning("Upstream unreachable (%s)", type(error).__name__)
                return JSONResponse({"detail": "Privora isn't reachable right now"}, status_code=502)
        LOG.info("%s %s -> %s", request.method, path, reply.status_code)
        return Response(reply.content, status_code=reply.status_code,
                        headers={key: value for key, value in reply.headers.items() if key.lower() not in DROP_RESPONSE})

    return Starlette(routes=[Route("/{path:path}", forward, methods=["GET", "POST", "DELETE", "PUT", "PATCH", "HEAD"])])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--upstream", default="http://127.0.0.1:8002", help="the workspace instance (default: Sandbox)")
    parser.add_argument("--port", type=int, default=8470)
    args = parser.parse_args(argv)
    if httpx.URL(args.upstream).host not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("--upstream must be this machine's instance (127.0.0.1)")
    import uvicorn
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    uvicorn.run(create_app(args.upstream), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
