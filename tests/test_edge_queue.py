"""Edge cases for the durable work queue (privora/tasks.py)."""
from datetime import timedelta

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from privora.db import Receipt, now
from privora.models import Task
from tests.test_workspace import SAFE, TRAINING, drain, harness, statuses  # noqa: F401 - harness is a fixture


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="EDGE-19: two simultaneous submits with one client_task_id raise IntegrityError instead of returning the task")
async def test_simultaneous_duplicate_submit_returns_the_same_task(harness):
    build, _, db_factory = harness
    app = build()
    queue = app.state.queue
    outcome = {}
    async with app.router.lifespan_context(app):
        await app.state.refresh("coder")

        # The other submit lands between this submit's "already exists?" check and its insert,
        # exactly as a retrying agent's second request would on a second connection.
        @event.listens_for(Session, "before_flush", once=True)
        def racing_submit(session, *_):
            outcome["first"] = queue.submit("ana", "ana-review", "secret-code", "same-id")["id"]

        try:
            outcome["second"] = queue.submit("ana", "ana-review", "secret-code", "same-id")["id"]
        except Exception as error:  # noqa: BLE001 - recorded and asserted below
            outcome["error"] = type(error).__name__
    with db_factory() as db:
        assert len(list(db.scalars(select(Task).where(Task.client_task_id == "same-id")))) == 1  # never duplicated
    assert outcome.get("second") == outcome.get("first"), outcome


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="EDGE-20: a receiver that exited while idle turns the next task INTERRUPTED though nothing was sent")
async def test_receiver_that_died_while_idle_does_not_lose_the_next_task(harness):
    build, _, db_factory = harness
    app = build()
    queue = app.state.queue
    async with app.router.lifespan_context(app):
        await app.state.refresh("coder")
        queue.submit("ana", "ana-review", "secret-code", "first")
        await drain(queue)
        assert statuses(db_factory)["first"][0] == "DELIVERED"
        # The receiver subprocess exits between tasks (crash, OOM kill); its pooled session stays cached.
        _, stop, owner = queue.pool.sessions["receiver:coder"]
        stop.set()
        await owner
        queue.submit("ana", "ana-review", "secret-code", "second")
        await drain(queue)
        with db_factory() as db:
            task = db.scalar(select(Task).where(Task.client_task_id == "second"))
            delivered_bytes = db.get(Receipt, task.id)
    state = statuses(db_factory)["second"]
    assert delivered_bytes is None or state[0] == "DELIVERED"
    # Nothing reached the receiver, so the task should be retried and delivered, not abandoned.
    assert state[0] == "DELIVERED", state


async def test_same_request_twice_in_sequence_is_one_task(harness):
    build, _, db_factory = harness
    app = build()
    async with app.router.lifespan_context(app):
        await app.state.refresh("coder")
        first = app.state.queue.submit("ana", "ana-review", "secret-code", "dup")
        second = app.state.queue.submit("ana", "ana-review", "secret-code", "dup")
        await drain(app.state.queue)
    assert first["id"] == second["id"]
    with db_factory() as db:
        assert len(list(db.scalars(select(Receipt)))) == 1


async def test_many_requests_at_once_are_each_delivered_once(harness):
    build, _, db_factory = harness
    app = build()
    queue = app.state.queue
    async with app.router.lifespan_context(app):
        await app.state.refresh("coder")
        await app.state.refresh("helpdesk")
        for number in range(40):
            queue.submit("ana", "ana-review", "secret-code", f"a{number}")
            queue.submit("ben", "ben-triage", "ticket", f"b{number}")
        await drain(queue, limit=200)
    with db_factory() as db:
        tasks = list(db.scalars(select(Task)))
        receipts = {row.request_id for row in db.scalars(select(Receipt))}
    assert len(tasks) == 80 and all(task.status == "DELIVERED" for task in tasks)
    assert receipts == {task.id for task in tasks}


async def test_requests_that_expire_while_waiting_or_queued(harness):
    build, policies, db_factory = harness
    policies["coder"] = TRAINING
    app = build()
    queue = app.state.queue
    async with app.router.lifespan_context(app):
        await app.state.refresh("coder")
        await app.state.refresh("helpdesk")
        queue.submit("ana", "ana-review", "secret-code", "waiting")
        await drain(queue)
        queue.submit("ben", "ben-triage", "ticket", "queued")
        with db_factory.begin() as db:
            for task in db.scalars(select(Task)):
                task.expires_at = now() - timedelta(seconds=1)
        queue.reconcile_waiting()
        await drain(queue)
        policies["coder"] = SAFE                       # terms become acceptable after expiry
        await app.state.refresh("coder")
        await drain(queue)
    assert statuses(db_factory) == {"waiting": ("EXPIRED", "TASK_EXPIRED"), "queued": ("EXPIRED", "TASK_EXPIRED")}
    with db_factory() as db:
        assert not list(db.scalars(select(Receipt)))


async def test_restart_mid_delivery_never_resends(harness):
    build, _, db_factory = harness
    app = build()
    queue = app.state.queue
    async with app.router.lifespan_context(app):
        await app.state.refresh("coder")
        unknown = queue.submit("ana", "ana-review", "secret-code", "no-receipt")["id"]
        arrived = queue.submit("ana", "ana-public", "public-note", "has-receipt")["id"]
        with db_factory.begin() as db:
            for task in db.scalars(select(Task)):
                task.status = "RUNNING"
            db.add(Receipt(request_id=arrived, receiver="coder"))
    restarted = build()                                # a new process: lifespan runs recover()
    async with restarted.router.lifespan_context(restarted):
        await drain(restarted.state.queue)
    with db_factory() as db:
        assert db.get(Task, unknown).status == "INTERRUPTED"
        assert db.get(Task, arrived).status == "DELIVERED"
        assert db.get(Receipt, unknown) is None
