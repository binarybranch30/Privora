"""Data behind the dashboard's new visuals: the hold countdown on held tasks, rerouted work on the overview, and the
agents that called Privora's MCP tools recently."""
from datetime import timedelta

from sqlalchemy import select, update

from privora.db import now
from privora.models import Task, TaskEvent
from tests.test_edge_policy_changes import signed_in
from tests.test_reroute import rerouting, start
from tests.test_workspace import SAFE, TOKENS, TRAINING, drain, harness, mcp_call  # noqa: F401 - harness is a fixture


def limit(minutes, action="escalate"):
    def edit(registry):
        registry.workflow("ana-review").max_hold_minutes = minutes
        registry.workflow("ana-review").when_held_too_long = action
    return edit


async def test_held_tasks_carry_their_hold_countdown(harness):
    build, policies, db_factory = harness
    policies["coder"] = TRAINING
    app = build(registry_edit=limit(30))
    async with app.router.lifespan_context(app):
        await start(app, "coder")
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
        app.state.queue.submit("ana", "ana-public", "public-note", "p1")
        await drain(app.state.queue)
        with db_factory.begin() as db:
            task_id = db.scalar(select(Task.id).where(Task.client_task_id == "c1"))
            db.execute(update(TaskEvent).where(TaskEvent.task_id == task_id, TaskEvent.status == "WAITING_POLICY")
                       .values(at=now() - timedelta(minutes=10)))
        async with signed_in(app) as (http, auth):
            held = (await http.get(f"/api/tasks/{task_id}", headers=auth)).json()
            listed = (await http.get("/api/tasks", headers=auth)).json()
    hold = held["hold"]
    assert (hold["limit_minutes"], hold["action"], hold["overdue"]) == (30, "escalate", False)
    assert hold["since"] and hold["deadline"]
    items = listed if isinstance(listed, list) else listed.get("tasks", listed.get("items", []))
    public = next(item for item in items if item["client_task_id"] == "p1")
    assert public["hold"] is None                                  # delivered work has no countdown


async def test_held_task_without_a_limit_still_says_since_when(harness):
    build, policies, db_factory = harness
    policies["coder"] = TRAINING
    app = build()
    async with app.router.lifespan_context(app):
        await start(app, "coder")
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(app.state.queue)
        with db_factory() as db:
            task_id = db.scalar(select(Task.id).where(Task.client_task_id == "c1"))
        async with signed_in(app) as (http, auth):
            hold = (await http.get(f"/api/tasks/{task_id}", headers=auth)).json()["hold"]
    assert hold["since"] and hold["limit_minutes"] is None and hold["deadline"] is None and hold["overdue"] is False


async def test_overview_counts_work_moved_to_a_backup(harness):
    build, policies, db_factory = harness
    policies["coder"], policies["helpdesk"] = TRAINING, SAFE
    app = build(registry_edit=rerouting())
    async with app.router.lifespan_context(app):
        await start(app, "coder", "helpdesk")
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(app.state.queue)
        async with signed_in(app) as (http, auth):
            overview = (await http.get("/api/overview", headers=auth)).json()
    assert overview["rerouted_24h"] == 1


async def test_recent_agents_lists_who_called_which_tools(harness):
    build, policies, _ = harness
    app = build()
    async with app.router.lifespan_context(app):
        await start(app, "coder")
        await mcp_call(app, TOKENS["ana"], "list_my_workflows", {})
        await mcp_call(app, TOKENS["ana"], "check_transfer", {"workflow_id": "ana-review", "resource_id": "secret-code"})
        await mcp_call(app, TOKENS["ben"], "list_my_tasks", {})
        async with signed_in(app) as (http, auth):
            recent = (await http.get("/api/agents/recent", headers=auth)).json()
            refused = await http.get("/api/agents/recent")
    agents = {item["actor"]["id"]: item for item in recent["agents"]}
    assert recent["calls"] == 3 and set(agents) == {"ana", "ben"}
    assert agents["ana"]["tools"] == {"list_my_workflows": 1, "check_transfer": 1}
    assert agents["ana"]["actor"]["name"] == "Ana" and agents["ben"]["last_tool"] == "list_my_tasks"
    assert refused.status_code in (401, 403)


async def test_fallback_routes_show_where_work_goes_now(harness):
    """GET /api/fallbacks: each workflow's own provider then its backups, decided now; the lit one is where work goes."""
    build, policies, db_factory = harness
    policies["coder"], policies["helpdesk"] = SAFE, SAFE
    app = build(registry_edit=rerouting())
    async with app.router.lifespan_context(app):
        await start(app, "coder", "helpdesk")
        async with signed_in(app) as (http, auth):
            def review():
                return http.get("/api/fallbacks", headers=auth)
            first = (await review()).json()
            policies["coder"] = TRAINING
            await app.state.refresh("coder")
            app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
            await drain(app.state.queue)
            moved = (await review()).json()
            policies["helpdesk"] = TRAINING
            await app.state.refresh("helpdesk")
            waiting = (await review()).json()
    def flow(body):
        return next(item for item in body["workflows"] if item["id"] == "ana-review")
    assert first["reroute"] is True and first["with_backup"] >= 1
    start_route = flow(first)
    assert [stop["id"] for stop in start_route["route"]] == ["coder", "helpdesk"]
    assert (start_route["state"], start_route["active"]) == ("PRIMARY", "coder")
    after = flow(moved)
    assert (after["state"], after["active"]) == ("BACKUP", "helpdesk")
    assert after["route"][0]["decision"] == "REVIEW_REQUIRED" and after["route"][0]["reason"] == "TRAINING_ALLOWED"
    assert after["moved_24h"] == {"helpdesk": 1}
    stuck = flow(waiting)
    assert (stuck["state"], stuck["active"]) == ("WAITING", None)
    assert not any(stop["active"] for stop in stuck["route"])
