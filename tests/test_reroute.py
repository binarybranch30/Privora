"""F1: held confidential work moves to a workflow's pre-approved alternative (proposed, awaiting approval).

The move happens only with workspace.reroute on, only to a provider the registry lists for that workflow, only when
the same deterministic evaluate() allows that provider now, never for work that reached a receiver, and it is a
single rewrite of the task row, so a restart can't repeat or duplicate it.
"""
from datetime import timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from privora.db import Receipt, now
from privora.models import Task, TaskEvent
from privora.registry import Registry
from tests.test_edge_policy_changes import signed_in
from tests.test_workspace import SAFE, TRAINING, drain, harness, registry_for, statuses  # noqa: F401 - harness is a fixture


def rerouting(*, on=True, alternatives=("helpdesk",), public_allowed=True):
    def edit(registry):
        registry.workspace.reroute = on
        registry.provider("helpdesk").processors = ["ticket_classify", "code_findings", "summarize"]
        registry.workflow("ana-review").alternatives = list(alternatives)
        registry.workflow("ana-public").alternatives = list(alternatives)
        registry.rule.public_allowed = public_allowed
    return edit


def task(db_factory, client_task_id):
    with db_factory() as db:
        row = db.scalar(select(Task).where(Task.client_task_id == client_task_id))
        db.expunge(row)
        return row


def events(db_factory, client_task_id):
    with db_factory() as db:
        task_id = db.scalar(select(Task.id).where(Task.client_task_id == client_task_id))
        return [(event.status, event.reason, event.trace) for event in
                db.scalars(select(TaskEvent).where(TaskEvent.task_id == task_id).order_by(TaskEvent.id))]


async def start(app, *providers):
    for provider in providers:
        await app.state.refresh(provider)


async def test_held_work_moves_to_an_approved_alternative_and_its_receipt_names_it(harness):
    build, policies, db_factory = harness
    policies["coder"], policies["helpdesk"] = TRAINING, SAFE
    app = build(registry_edit=rerouting())
    async with app.router.lifespan_context(app):
        await start(app, "coder", "helpdesk")
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(app.state.queue)
        moved = task(db_factory, "c1")
        assert (moved.status, moved.provider_id) == ("DELIVERED", "helpdesk")
        with db_factory() as db:
            assert db.get(Receipt, moved.id).receiver == "helpdesk"
        history = events(db_factory, "c1")
        assert [status for status, _, _ in history] == ["QUEUED", "WAITING_POLICY", "REROUTED", "ADMITTED", "DELIVERED"]
        step = history[2][2][0]
        assert (step["check"], step["from"], step["to"], step["held_reason"]) == ("reroute", "coder", "helpdesk", "TRAINING_ALLOWED")
        assert "Coder → Helpdesk" in step["observed"]
        async with signed_in(app) as (http, auth):
            view = (await http.get(f"/api/tasks/{moved.id}", headers=auth)).json()
            radius = (await http.get("/api/services/coder/blast-radius", headers=auth)).json()
            into = (await http.get("/api/services/helpdesk/blast-radius", headers=auth)).json()
    assert view["rerouted_from"] == {"id": "coder", "name": "Coder"}
    assert view["delivery"]["provider"] == "Helpdesk" and view["receipt"]["receiver"] == "helpdesk"
    assert radius["rerouted"]["away"] == {"DELIVERED": 1} and radius["rerouted"]["alternatives"][0]["alternatives"] == ["helpdesk"]
    assert into["rerouted"]["in"] == {"DELIVERED": 1}


async def test_change_page_lists_rerouted_work(harness):
    build, policies, db_factory = harness
    policies["coder"], policies["helpdesk"] = SAFE, SAFE
    app = build(registry_edit=rerouting())
    async with app.router.lifespan_context(app):
        await start(app, "coder", "helpdesk")
        policies["coder"] = TRAINING
        observed = await app.state.refresh("coder")
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(app.state.queue)
        async with signed_in(app) as (http, auth):
            change = (await http.get(f"/api/changes/{observed['change_id']}", headers=auth)).json()
    assert len(change["rerouted"]) == 1
    entry = change["rerouted"][0]
    assert (entry["from"], entry["to"], entry["held_reason"]) == ("coder", "helpdesk", "TRAINING_ALLOWED")
    assert entry["task"]["status"] == "DELIVERED" and entry["task"]["rerouted_from"]["id"] == "coder"


async def test_off_by_default_held_work_only_waits(harness):
    build, policies, db_factory = harness
    policies["coder"], policies["helpdesk"] = TRAINING, SAFE
    app = build(registry_edit=rerouting(on=False))
    async with app.router.lifespan_context(app):
        await start(app, "coder", "helpdesk")
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(app.state.queue)
        app.state.queue.reconcile_waiting()
        check = app.state.queue.check("ana", "ana-review", "secret-code")
    held = task(db_factory, "c1")
    assert (held.status, held.provider_id) == ("WAITING_POLICY", "coder")
    assert "REROUTED" not in [status for status, _, _ in events(db_factory, "c1")]
    assert check["outcome"] == "WOULD_WAIT" and check["would_reroute_to"] is None


async def test_never_to_an_unlisted_provider(harness):
    build, policies, db_factory = harness
    policies["coder"], policies["helpdesk"] = TRAINING, SAFE
    app = build(registry_edit=rerouting(alternatives=()))     # helpdesk is approved and able, but not listed
    async with app.router.lifespan_context(app):
        await start(app, "coder", "helpdesk")
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(app.state.queue)
        app.state.queue.reconcile_waiting()
    assert (task(db_factory, "c1").status, task(db_factory, "c1").provider_id) == ("WAITING_POLICY", "coder")


async def test_never_to_an_alternative_the_rule_does_not_allow_now(harness):
    build, policies, db_factory = harness
    policies["coder"], policies["helpdesk"] = TRAINING, TRAINING
    app = build(registry_edit=rerouting())
    async with app.router.lifespan_context(app):
        queue = app.state.queue
        await start(app, "coder", "helpdesk")
        queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(queue)
        queue.reconcile_waiting()
        assert (task(db_factory, "c1").status, task(db_factory, "c1").provider_id) == ("WAITING_POLICY", "coder")
        assert queue.check("ana", "ana-review", "secret-code")["would_reroute_to"] is None
        # The alternative's terms now meet the rule: the next re-check moves the work there.
        assert queue.check("ana", "ana-review", "secret-code")["outcome"] == "WOULD_WAIT"
        policies["helpdesk"] = SAFE
        await app.state.refresh("helpdesk")
        assert queue.check("ana", "ana-review", "secret-code")["would_reroute_to"] == {"id": "helpdesk", "name": "Helpdesk"}
        # Reading the alternative's new terms re-checks held work, which moves it there.
        assert (task(db_factory, "c1").status, task(db_factory, "c1").provider_id) == ("QUEUED", "helpdesk")
        await drain(queue)
    assert (task(db_factory, "c1").status, task(db_factory, "c1").provider_id) == ("DELIVERED", "helpdesk")


async def test_stale_alternative_terms_do_not_qualify(harness):
    build, policies, db_factory = harness
    policies["coder"], policies["helpdesk"] = TRAINING, SAFE
    app = build(registry_edit=rerouting())
    async with app.router.lifespan_context(app):
        await start(app, "coder", "helpdesk")
        from privora.db import Service
        with db_factory.begin() as db:   # helpdesk's last good read is older than the grace period
            db.get(Service, "helpdesk").last_checked = now() - timedelta(hours=2)
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(app.state.queue)
    assert task(db_factory, "c1").provider_id == "coder"


async def test_public_work_stays_where_it_is(harness):
    build, policies, db_factory = harness
    policies["coder"], policies["helpdesk"] = TRAINING, SAFE
    app = build(registry_edit=rerouting(public_allowed=False))
    async with app.router.lifespan_context(app):
        await start(app, "coder", "helpdesk")
        app.state.queue.submit("ana", "ana-public", "public-note", "p1")
        await drain(app.state.queue)
    public = task(db_factory, "p1")
    assert (public.status, public.provider_id) == ("BLOCKED", "coder")


async def test_work_that_reached_a_receiver_never_moves(harness):
    build, policies, db_factory = harness
    policies["coder"], policies["helpdesk"] = TRAINING, TRAINING
    app = build(registry_edit=rerouting())
    async with app.router.lifespan_context(app):
        queue = app.state.queue
        await start(app, "coder", "helpdesk")
        queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(queue)
        held = task(db_factory, "c1")
        with db_factory.begin() as db:   # a receipt exists for this request, however it got there
            db.add(Receipt(request_id=held.id, processor="code_findings", input_sha256="0" * 64, result={}, receiver="coder"))
        policies["helpdesk"] = SAFE
        await app.state.refresh("helpdesk")
        queue.reconcile_waiting()
    assert task(db_factory, "c1").provider_id == "coder"
    assert "REROUTED" not in [status for status, _, _ in events(db_factory, "c1")]


async def test_restart_neither_repeats_nor_duplicates_a_reroute(harness):
    build, policies, db_factory = harness
    policies["coder"], policies["helpdesk"] = TRAINING, SAFE
    app = build(registry_edit=rerouting())
    async with app.router.lifespan_context(app):
        await start(app, "coder", "helpdesk")
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
        assert await app.state.queue.process_next()     # held and rerouted in one step; not yet delivered
    assert (task(db_factory, "c1").status, task(db_factory, "c1").provider_id) == ("QUEUED", "helpdesk")
    for _ in range(2):                                     # two restarts
        app = build(registry_edit=rerouting())
        async with app.router.lifespan_context(app):
            await start(app, "coder", "helpdesk")
            app.state.queue.reconcile_waiting()
            await drain(app.state.queue)
            app.state.queue.submit("ana", "ana-review", "secret-code", "c1")   # the agent retries: same task
    assert [status for status, _, _ in events(db_factory, "c1")].count("REROUTED") == 1
    with db_factory() as db:
        assert db.scalar(select(func.count()).select_from(Task)) == 1
        assert db.scalar(select(func.count()).select_from(Receipt)) == 1
    assert statuses(db_factory)["c1"][0] == "DELIVERED"


async def test_interrupted_delivery_is_never_rerouted(harness):
    build, policies, db_factory = harness
    policies["coder"], policies["helpdesk"] = SAFE, SAFE
    app = build(registry_edit=rerouting())
    async with app.router.lifespan_context(app):
        await start(app, "coder", "helpdesk")
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
    with db_factory.begin() as db:     # the instance stopped mid-delivery
        db.scalar(select(Task).where(Task.client_task_id == "c1")).status = "RUNNING"
    policies["coder"] = TRAINING
    app = build(registry_edit=rerouting())
    async with app.router.lifespan_context(app):
        await start(app, "coder", "helpdesk")
        app.state.queue.reconcile_waiting()
        await drain(app.state.queue)
    assert (task(db_factory, "c1").status, task(db_factory, "c1").provider_id) == ("INTERRUPTED", "coder")


async def test_moves_are_capped(harness):
    build, policies, db_factory = harness
    policies["coder"], policies["helpdesk"] = TRAINING, TRAINING
    app = build(registry_edit=rerouting())
    async with app.router.lifespan_context(app):
        queue = app.state.queue
        await start(app, "coder", "helpdesk")
        queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(queue)
        held = task(db_factory, "c1")
        with db_factory.begin() as db:
            for _ in range(3):
                db.add(TaskEvent(task_id=held.id, status="REROUTED", reason="REROUTED"))
        policies["helpdesk"] = SAFE
        await app.state.refresh("helpdesk")
        queue.reconcile_waiting()
    assert task(db_factory, "c1").provider_id == "coder"


@pytest.mark.parametrize("alternatives, message", [
    (["nowhere"], "unknown alternative"),
    (["coder"], "its own provider"),
    (["helpdesk", "helpdesk"], "twice"),
    (["helpdesk"], "does not offer"),          # helpdesk only offers ticket_classify in this registry
])
def test_registry_checks_alternatives(tmp_path, alternatives, message):
    data = registry_for(tmp_path).model_dump()
    data["workflows"][0]["alternatives"] = alternatives
    with pytest.raises(ValidationError, match=message):
        Registry.model_validate(data)


def test_alternatives_are_off_unless_reroute_is_on(tmp_path):
    data = registry_for(tmp_path).model_dump()
    data["providers"][1]["processors"].append("code_findings")
    data["workflows"][0]["alternatives"] = ["helpdesk"]
    registry = Registry.model_validate(data)
    assert registry.workspace.reroute is False and registry.workflow("ana-review").alternatives == ["helpdesk"]
