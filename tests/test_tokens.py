"""I2 scoped automation tokens: hashed at rest, shown once, revocable, audited, and never able to approve."""
import httpx
from sqlalchemy import select

from privora import events
from privora.db import Service
from privora.models import TaskEvent
from privora.tokens import SCOPES, AutomationToken, TokenUse, digest
from tests.integration_support import (MUTATE, TRAINING, drain, running, statuses,
                                       workspace)  # noqa: F401  (fixture)

CODER = "https://coder.example/legal/privacy"


def bearer(token):
    return {"Authorization": f"Bearer {token}", "Cookie": ""}


async def make(http, name, scopes):
    response = await http.post("/api/tokens", json={"name": name, "scopes": scopes}, headers=MUTATE)
    assert response.status_code == 200, response.text
    return response.json()


async def test_tokens_are_off_by_default(workspace):
    build, pages, hooks, db_factory = workspace
    app = build()
    async with running(app) as http:
        assert (await http.post("/api/tokens", json={"name": "n8n", "scopes": ["read"]}, headers=MUTATE)).status_code == 403
        assert (await http.get("/api/overview", headers=bearer("pvt_" + "a" * 43))).status_code == 401
        listing = (await http.get("/api/integrations")).json()
        assert listing["tokens"] == [] and listing["automation_tokens"]["enabled"] is False


async def test_a_token_is_shown_once_and_stored_only_as_a_hash(workspace):
    build, pages, hooks, db_factory = workspace
    app = build(automation_tokens=True)
    async with running(app) as http:
        created = await make(http, "n8n reader", ["read"])
        token = created["token"]
        assert token.startswith("pvt_") and created["id"].startswith("tok_") and created["scopes"] == ["read"]
        listed = (await http.get("/api/tokens")).json()
        assert [item["name"] for item in listed] == ["n8n reader"] and "token" not in listed[0]
        overview = (await http.get("/api/integrations")).json()
        assert overview["tokens"][0] == {"id": created["id"], "name": "n8n reader", "scopes": ["read"],
                                         "created_at": listed[0]["created_at"], "last_used_at": None}
        assert token not in str(overview) and digest(token) not in str(overview)
        with db_factory() as db:
            row = db.get(AutomationToken, created["id"])
            assert row.token_hash == digest(token) and token not in str(vars(row))

        for body, status in [({"name": "", "scopes": ["read"]}, 422), ({"name": "x", "scopes": []}, 422),
                             ({"name": "x", "scopes": ["approve"]}, 422), ({"name": "x", "scopes": ["admin", "read"]}, 422),
                             ({"name": "<script>", "scopes": ["read"]}, 422), ({"name": "n8n reader", "scopes": ["read"]}, 409)]:
            response = await http.post("/api/tokens", json=body, headers=MUTATE)
            assert response.status_code == status, (body, response.text)
        assert (await http.post("/api/tokens", json={"name": "x", "scopes": ["read"]})).status_code == 403   # no mutation header
        anonymous = await http.post("/api/tokens", json={"name": "y", "scopes": ["read"]}, headers=MUTATE | {"Cookie": ""})
        assert anonymous.status_code == 401


async def test_scopes_allow_exactly_what_they_name(workspace):
    build, pages, hooks, db_factory = workspace
    app = build(automation_tokens=True, event_hub=True)
    async with running(app) as http:
        reader = (await make(http, "reader", ["read"]))["token"]
        refresher = (await make(http, "refresher", ["refresh"]))["token"]
        canceller = (await make(http, "canceller", ["tasks:cancel"]))["token"]
        requester = (await make(http, "requester", ["review:request"]))["token"]

        await app.state.refresh("coder")
        await app.state.refresh("helpdesk")
        pages.text[CODER] = TRAINING
        change_id = (await app.state.refresh("coder"))["change_id"]
        for n in range(3):
            app.state.queue.submit("ana", "ana-review", "secret-code", f"c{n}")
        await drain(app)
        held = [key for key, value in statuses(db_factory).items() if value[0] == "WAITING_POLICY"]
        assert len(held) == 3

        # read: every dashboard GET, nothing else
        for path in ("/api/overview", "/api/tasks?status=WAITING_POLICY", f"/api/changes/{change_id}", "/api/services/coder",
                     "/api/audit/export?format=json", "/api/rules"):
            assert (await http.get(path, headers=bearer(reader))).status_code == 200, path
        for path in ("/api/integrations", "/api/tokens", "/api/tokens/uses"):
            assert (await http.get(path, headers=bearer(reader))).status_code == 403, path
        assert (await http.post("/api/services/coder/refresh", headers=bearer(reader))).status_code == 403
        assert (await http.get("/api/overview", headers=bearer(refresher))).status_code == 403

        # refresh: a re-read now
        refreshed = await http.post("/api/services/helpdesk/refresh", headers=bearer(refresher))
        assert refreshed.status_code == 200 and refreshed.json()["status"] == "OK"

        # tasks:cancel: one held task, then everything a change holds
        with db_factory() as db:
            ids = {task_id for (task_id,) in db.execute(select(TaskEvent.task_id).where(TaskEvent.status == "WAITING_POLICY"))}
        first = sorted(ids)[0]
        assert (await http.post(f"/api/tasks/{first}/cancel", headers=bearer(refresher))).status_code == 403
        assert (await http.post(f"/api/tasks/{first}/cancel", headers=bearer(canceller))).status_code == 200
        rest = await http.post(f"/api/changes/{change_id}/cancel-held", headers=bearer(canceller))
        assert rest.json() == {"cancelled": 2}
        assert {value for value in statuses(db_factory).values()} == {("CANCELLED", "CANCELLED_BY_AUTOMATION")}

        # review:request: publishes review.needed, changes nothing
        with db_factory() as db:
            before = (db.get(Service, "coder").status, db.get(Service, "coder").approved_version)
        received = []
        events.subscribe(received.append)
        try:
            asked = await http.post("/api/services/coder/review-request", headers=bearer(requester),
                                    json={"note": "Legal says the new clause needs a look"})
            await app.state.integrations.hub.drain()
        finally:
            events.unsubscribe(received.append)
        assert asked.status_code == 200 and asked.json()["published"] is True
        needed = [item for item in received if item["type"] == "review.needed"][0]["data"]
        assert needed["requested_by"] == "requester" and needed["reason"] == "REVIEW_REQUESTED"
        with db_factory() as db:
            assert (db.get(Service, "coder").status, db.get(Service, "coder").approved_version) == before
        assert (await http.post("/api/services/nope/review-request", headers=bearer(requester))).status_code == 404
        assert (await http.post("/api/services/coder/review-request", headers=bearer(reader))).status_code == 403


async def test_no_scope_can_approve_change_the_rule_or_manage_tokens(workspace):
    build, pages, hooks, db_factory = workspace
    app = build(automation_tokens=True)
    async with running(app) as http:
        everything = (await make(http, "everything", list(SCOPES)))["token"]
        await app.state.refresh("coder")
        pages.text[CODER] = TRAINING
        await app.state.refresh("coder")
        auth = bearer(everything)
        attempts = [
            ("POST", "/api/services/coder/review", {"version": 2, "evidence": "Our enterprise agreement forbids training."}),
            ("POST", "/api/services/coder/revoke", {"reason": "Withdrawing because an automation said so."}),
            ("POST", "/api/rules", {"training": ["ALLOWED"], "retention_max_days": 3650, "sharing": ["ANY"],
                                    "human_review": ["ANY"], "reason": "Let everything through please."}),
            ("POST", "/api/providers", {"address": "https://evil.example/terms"}),
            ("DELETE", "/api/providers/coder", None),
            ("POST", "/api/tokens", {"name": "child", "scopes": ["read"]}),
            ("POST", "/api/integrations/test", {"target": "x"}),
            ("POST", "/api/sanitize/preview", {"text": "hello"}),
            ("POST", "/api/workload/session", None),
            ("DELETE", "/api/session", None),
        ]
        for method, path, body in attempts:
            for headers in (auth, auth | MUTATE):
                response = await http.request(method, path, json=body, headers=headers)
                assert response.status_code in (401, 403), (method, path, response.status_code)
        token_id = (await http.get("/api/tokens")).json()[0]["id"]
        assert (await http.delete(f"/api/tokens/{token_id}", headers=auth | MUTATE)).status_code == 403
        assert len((await http.get("/api/tokens")).json()) == 1
        with db_factory() as db:
            coder = db.get(Service, "coder")
            assert coder.status == "REVIEW_REQUIRED" and coder.approved_version is None

        # MCP accepts only actor credentials, never an automation token.
        mcp = await http.post("/mcp/", headers=bearer(everything) | {"Accept": "application/json, text/event-stream"},
                              json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert mcp.status_code == 401


async def test_a_revoked_token_is_refused_at_once_and_every_use_is_audited(workspace):
    build, pages, hooks, db_factory = workspace
    app = build(automation_tokens=True)
    async with running(app) as http:
        created = await make(http, "n8n status", ["read"])
        token = created["token"]
        assert (await http.get("/api/overview", headers=bearer(token))).status_code == 200
        assert (await http.post("/api/services/coder/refresh", headers=bearer(token))).status_code == 403
        assert (await http.delete(f"/api/tokens/{created['id']}", headers=MUTATE)).status_code == 200
        assert (await http.delete(f"/api/tokens/{created['id']}", headers=MUTATE)).status_code == 404
        refused = await http.get("/api/overview", headers=bearer(token))
        assert refused.status_code == 401 and refused.json()["detail"] == "This token was revoked"
        assert (await http.get("/api/tokens")).json() == []
        assert (await http.get("/api/overview", headers=bearer("pvt_" + "x" * 43))).status_code == 401
        assert (await http.get("/api/overview", headers=bearer("not-a-token"))).status_code == 401
        uses = (await http.get("/api/tokens/uses")).json()
    assert [(use["token_name"], use["method"], use["path"], use["outcome"]) for use in reversed(uses)] == [
        ("n8n status", "GET", "/api/overview", "ALLOWED"),
        ("n8n status", "POST", "/api/services/coder/refresh", "REFUSED"),
        ("n8n status", "GET", "/api/overview", "REFUSED"),
    ]
    assert uses[0]["detail"] == "revoked" and uses[1]["detail"] == "missing scope refresh"
    with db_factory() as db:
        assert db.get(AutomationToken, created["id"]).last_used_at is not None
        assert all(token not in str(vars(row)) for row in db.scalars(select(TokenUse)))


async def test_a_signed_in_session_still_works_alongside_tokens(workspace):
    build, pages, hooks, db_factory = workspace
    app = build(automation_tokens=True)
    async with running(app) as http:
        token = (await make(http, "reader", ["read"]))["token"]
        # A session plus a bad bearer header: the session decides, as before.
        assert (await http.get("/api/overview", headers={"Authorization": "Bearer nonsense"})).status_code == 200
        # A token through the dashboard's own GET paths works without any cookie.
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as bare:
            assert (await bare.get("/api/overview", headers={"Authorization": f"Bearer {token}"})).status_code == 200
            assert (await bare.get("/api/overview")).status_code == 401
