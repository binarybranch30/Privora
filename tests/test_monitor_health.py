"""GET /api/monitor: read-only health of every watched terms page (backlog O2)."""
from datetime import timedelta

import httpx

from privora.db import Service, now
from privora.live_models import LiveSource
from tests.test_workspace import ADMIN, SAFE, harness  # noqa: F401 - harness is a fixture

HEADERS = {"X-Privora-Live": "1"}


def client(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost")


async def sign_in(http):
    assert (await http.post("/api/session", json={"secret": ADMIN}, headers=HEADERS)).status_code == 200
    return {"Cookie": "privora_session=" + http.cookies.get("privora_session", path="/api/ws/sandbox")}


def by_id(payload):
    return {item["id"]: item for item in payload["services"]}


async def test_monitor_needs_sign_in(harness):
    build, _, _ = harness
    app = build()
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as http:
            assert (await http.get("/api/monitor")).status_code == 401


async def test_monitor_reports_pending_then_ok(harness):
    build, _, _ = harness
    app = build()
    async with app.router.lifespan_context(app):
        async with client(app) as http:
            cookie = await sign_in(http)
            before = (await http.get("/api/monitor", headers=cookie)).json()
            assert before["check_seconds"] == 2 and before["stale_seconds"] == 600
            assert {item["state"] for item in before["services"]} == {"PENDING"}
            assert before["stale"] == []  # nothing read yet is not an outage

            await app.state.refresh("coder")
            await app.state.refresh("helpdesk")
            body = (await http.get("/api/monitor", headers=cookie)).json()
            coder = by_id(body)["coder"]
            assert coder["state"] == "OK" and coder["fetch_status"] == "OK" and coder["name"] == "Coder"
            assert coder["last_success"] and coder["last_attempt"]
            assert coder["seconds_since_success"] <= 2
            assert 598 <= coder["grace_remaining_seconds"] <= 600
            assert coder["policy_url"] == "https://policy.example/p/coder/privacy"
            assert body["stale"] == []
            assert ADMIN not in str(body)


async def test_failed_read_is_named_with_the_grace_left(harness):
    build, policies, db_factory = harness
    app = build()
    async with app.router.lifespan_context(app):
        await app.state.refresh("coder")
        await app.state.refresh("helpdesk")
        policies["coder"] = httpx.ConnectError("policy site stopped")
        assert (await app.state.refresh("coder"))["status"] == "FETCH_FAILED"
        async with client(app) as http:
            cookie = await sign_in(http)
            body = (await http.get("/api/monitor", headers=cookie)).json()
            coder, helpdesk = by_id(body)["coder"], by_id(body)["helpdesk"]
            assert coder["state"] == "FAILING" and coder["fetch_status"] == "FETCH_FAILED"
            assert 0 < coder["grace_remaining_seconds"] <= 600
            assert helpdesk["state"] == "OK"
            assert body["stale"] == ["coder"]
            assert body["services"][0]["id"] == "coder"  # problems sort first

            # Past the grace period the last good version stops deciding.
            with db_factory.begin() as db:
                db.get(Service, "coder").last_checked = now() - timedelta(seconds=700)
            coder = by_id((await http.get("/api/monitor", headers=cookie)).json())["coder"]
            assert coder["state"] == "EXPIRED" and coder["grace_remaining_seconds"] == 0
            assert coder["seconds_since_success"] >= 700

            # Reading again clears it.
            policies["coder"] = SAFE
            await app.state.refresh("coder")
            body = (await http.get("/api/monitor", headers=cookie)).json()
            assert by_id(body)["coder"]["state"] == "OK" and body["stale"] == []


async def test_never_read_and_failing_is_unreadable(harness):
    build, policies, _ = harness
    app = build()
    async with app.router.lifespan_context(app):
        policies["helpdesk"] = httpx.ConnectError("down")
        await app.state.refresh("helpdesk")
        async with client(app) as http:
            cookie = await sign_in(http)
            body = (await http.get("/api/monitor", headers=cookie)).json()
            helpdesk = by_id(body)["helpdesk"]
            assert helpdesk["state"] == "UNREADABLE"
            assert helpdesk["last_success"] is None and helpdesk["grace_remaining_seconds"] is None
            assert helpdesk["last_attempt"] is not None
            assert "helpdesk" in body["stale"]


async def test_a_monitor_that_stopped_reading_is_late(harness):
    build, _, db_factory = harness
    app = build()
    async with app.router.lifespan_context(app):
        await app.state.refresh("coder")
        with db_factory.begin() as db:
            # check_seconds is 2, so no attempt for 100 s means the monitor loop isn't running.
            db.get(LiveSource, "coder").last_attempt = now() - timedelta(seconds=100)
            db.get(Service, "coder").last_checked = now() - timedelta(seconds=100)
        async with client(app) as http:
            cookie = await sign_in(http)
            body = (await http.get("/api/monitor", headers=cookie)).json()
            coder = by_id(body)["coder"]
            assert coder["state"] == "LATE" and coder["seconds_since_attempt"] >= 100
            assert "coder" in body["stale"]
