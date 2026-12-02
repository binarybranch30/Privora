"""Request metrics and GET /api/observability (wHACKiest Brownie Challenge 3).

Every number is driven by real requests through the app; the unit tests at the end use a fake
clock only to check minute buckets and expiry.
"""
import json

import httpx

from privora.observability import RequestMetrics, percentile
from tests.test_workspace import ADMIN, TOKENS, admin_client, harness, mcp_call  # noqa: F401 - harness is a fixture

BASE = "http://localhost"


async def snapshot(http, minutes=5):
    response = await http.get(f"/api/observability?minutes={minutes}")
    assert response.status_code == 200
    return response.json()


def routes(payload):
    return {row["route"]: row for row in payload["routes"]}


async def test_observability_needs_sign_in(harness):
    build, _, _ = harness
    app = build()
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as http:
            assert (await http.get("/api/observability")).status_code == 401


async def test_counts_failures_latency_and_route_templates_from_real_requests(harness):
    build, _, _ = harness
    app = build()
    async with app.router.lifespan_context(app):
        async with admin_client(app) as http:              # 1: POST /api/session
            for _ in range(3):                               # 2-4
                assert (await http.get("/api/overview")).status_code == 200
            assert (await http.get("/api/tasks/does-not-exist-7f3a")).status_code == 404   # 5
            assert (await http.get("/api/services/coder")).status_code == 200              # 6
            assert (await http.get("/api/no-such-page")).status_code == 404                # 7
            assert (await http.post("/mcp/", json={})).status_code == 401                  # 8: no MCP credential
            data = await snapshot(http)
            again = await snapshot(http)

    window = data["window"]
    assert data["requests_last_minute"] == 8
    assert window["requests"] == 8
    assert (window["client_errors"], window["server_errors"], window["failed"]) == (3, 0, 3)
    assert window["failure_rate"] == 3 / 8 and window["error_rate"] == 0
    assert window["avg_ms"] > 0 and window["p95_ms"] > 0
    assert sum(point["requests"] for point in data["series"]) == 8 and len(data["series"]) == 60

    table = routes(data)
    assert table["GET /api/overview"]["requests"] == 3
    assert table["GET /api/tasks/{task_id}"] == table["GET /api/tasks/{task_id}"] | {"requests": 1, "client_errors": 1}
    assert table["GET /api/services/{service_id}"]["requests"] == 1
    assert table["GET (unmatched)"]["client_errors"] == 1
    assert table["POST /mcp/"]["client_errors"] == 1
    for row in table.values():
        assert row["avg_ms"] is not None and row["p95_ms"] is not None

    # The log shows templates, never raw IDs, and newest first.
    assert [entry["route"] for entry in data["recent"]][:2] == ["/mcp/", "(unmatched)"]
    assert "does-not-exist-7f3a" not in json.dumps(data)
    # This page's own polling is left out of the numbers but reported.
    assert again["window"]["requests"] == 8
    # A snapshot is taken before its own request finishes, so the second one sees the first.
    assert again["excluded"] == {"route": "/api/observability", "requests": 1}


async def test_server_errors_are_counted_as_errors(harness):
    build, _, _ = harness
    app = build()

    @app.get("/api/test-only-failure")
    async def failure():
        raise RuntimeError("a deliberate failure for this test")

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url=BASE) as http:
            assert (await http.get("/api/test-only-failure")).status_code == 500
            assert (await http.get("/api/test-only-failure")).status_code == 500
            assert (await http.get("/api/health")).status_code == 200
        async with admin_client(app) as http:
            data = await snapshot(http)
    window = data["window"]
    assert (window["requests"], window["server_errors"], window["client_errors"]) == (4, 2, 0)   # + the sign-in
    assert window["error_rate"] == 0.5 and window["failure_rate"] == 0.5
    assert routes(data)["GET /api/test-only-failure"]["server_errors"] == 2
    assert data["series"][-1]["server_errors"] + data["series"][-2]["server_errors"] == 2


async def test_active_clients_are_counted_without_storing_credentials(harness):
    build, _, _ = harness
    app = build()
    async with app.router.lifespan_context(app):
        await app.state.refresh("coder")
        async with admin_client(app) as first, admin_client(app) as second:
            await first.get("/api/overview")
            await second.get("/api/overview")
            listed = await mcp_call(app, TOKENS["ana"], "list_my_workflows", {})
            assert not listed.isError
            data = await snapshot(first)
            cookies = [first.headers["Cookie"], second.headers["Cookie"]]
    active = data["active"]
    # Two browser sessions, one agent token, and the sign-in requests (no cookie yet) from one address.
    assert active["by_kind"] == {"browser": 2, "agent": 1, "anonymous": 1}
    assert active["clients"] == 4 and active["window_seconds"] == 300
    assert routes(data)["POST /mcp/"]["requests"] >= 2              # initialize + the tool call, all 200/202
    assert routes(data)["POST /mcp/"]["client_errors"] == 0

    stored = json.dumps(data) + repr(app.state.metrics._clients) + repr(list(app.state.metrics._recent))
    for secret in [ADMIN, TOKENS["ana"], *(cookie.split("=", 1)[1] for cookie in cookies)]:
        assert secret not in stored
    assert all(len(key) == 16 for key in app.state.metrics._clients)


async def test_the_window_parameter_is_bounded(harness):
    build, _, _ = harness
    app = build()
    async with app.router.lifespan_context(app):
        async with admin_client(app) as http:
            assert (await snapshot(http, minutes=500))["window_minutes"] == 60
            assert (await snapshot(http, minutes=0))["window_minutes"] == 1
            assert (await http.get("/api/observability?minutes=lots")).status_code == 422


# ----------------------------------------------------------------- unit: buckets, percentile, expiry
class Clock:
    def __init__(self, at):
        self.at = at

    def __call__(self):
        return self.at


def test_percentile_uses_nearest_rank():
    assert percentile([], 0.95) is None
    assert percentile(list(range(1, 101)), 0.95) == 95
    assert percentile([5.0], 0.95) == 5.0


def test_minute_buckets_latency_and_active_expiry():
    clock = Clock(1_800_000_000.0)                   # on a minute boundary
    metrics = RequestMetrics(clock=clock)
    for ms in range(1, 101):
        metrics.record(method="GET", route="/api/overview", status=200, ms=float(ms), client_kind="browser", client_key="a" * 16)
    clock.at += 60
    metrics.record(method="GET", route="/api/tasks/{task_id}", status=404, ms=10.0, client_kind="anonymous", client_key="b" * 16)
    metrics.record(method="POST", route="/mcp/", status=503, ms=30.0, client_kind="agent", client_key="c" * 16)

    data = metrics.snapshot(5)
    assert [point["requests"] for point in data["series"][-2:]] == [100, 2]
    assert data["series"][-2]["avg_ms"] == 50.5 and data["series"][-2]["p95_ms"] == 95
    assert data["requests_last_minute"] == 2                    # rolling 60 s
    assert data["window"]["requests"] == 102 and data["window"]["failed"] == 2 and data["window"]["server_errors"] == 1
    assert data["active"]["clients"] == 3

    assert metrics.snapshot(1)["window"]["requests"] == 2       # only the current minute

    clock.at += 299                                            # the first client was last seen 359 s ago
    assert metrics.snapshot()["active"]["by_kind"] == {"anonymous": 1, "agent": 1}
    clock.at += 60 * 61                                        # everything leaves the hour of history
    later = metrics.snapshot(60)
    assert later["window"]["requests"] == 0 and later["active"]["clients"] == 0
    assert sum(point["requests"] for point in later["series"]) == 0
    assert later["lifetime"]["requests"] == 102


def test_latency_samples_stay_bounded():
    clock = Clock(1_800_000_000.0)
    metrics = RequestMetrics(clock=clock)
    for index in range(12_000):
        metrics.record(method="GET", route="/api/overview", status=200, ms=float(index % 100), client_kind="browser", client_key="a" * 16)
    bucket = metrics._minutes[-1]
    assert len(bucket.overall.samples) == 5000 and len(bucket.routes["GET /api/overview"].samples) == 1000
    assert metrics.snapshot()["window"]["requests"] == 12_000
