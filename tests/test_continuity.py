"""Keeping work moving (proposed, awaiting approval): business hours, hold limits and the redacted fallback.

Held work never expires outside business hours; a workflow's hold limit escalates, stops or (only when the
workspace allows it) sends a redacted copy that the engine judges as public data and that is refused outright when
the redaction finds anything it isn't sure of. All of it is off unless the workspace file asks for it.
"""
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError
from sqlalchemy import select, update

from privora.continuity import BusinessHours, briefing, briefing_text, due_briefing, parse_days, redact_for_fallback
from privora.db import Receipt, now
from privora.models import Task, TaskEvent
from privora.registry import Registry
from tests.test_reroute import events, start, task
from tests.test_workspace import SAFE, TRAINING, drain, harness, registry_for  # noqa: F401 - harness is a fixture

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def closed_today():
    """business_days that exclude today (UTC), so the workspace is closed right now."""
    return DAYS[(now().weekday() + 3) % 7]


def always_open(registry):
    registry.workspace.business_hours = "00:00-23:59"
    registry.workspace.business_days = "mon-sun"


def limit(workflow_id, minutes=5, action="escalate", *, redacted=False, hours=None):
    def edit(registry):
        registry.workflow(workflow_id).max_hold_minutes = minutes
        registry.workflow(workflow_id).when_held_too_long = action
        registry.workspace.redacted_fallback = redacted
        if hours:
            hours(registry)
    return edit


def backdate_wait(db_factory, client_task_id, minutes):
    with db_factory.begin() as db:
        task_id = db.scalar(select(Task.id).where(Task.client_task_id == client_task_id))
        db.execute(update(TaskEvent).where(TaskEvent.task_id == task_id, TaskEvent.status == "WAITING_POLICY")
                   .values(at=now() - timedelta(minutes=minutes)))


def expire_now(db_factory, client_task_id):
    with db_factory.begin() as db:
        db.execute(update(Task).where(Task.client_task_id == client_task_id).values(expires_at=now() - timedelta(minutes=1)))


def statuses_of(db_factory, client_task_id):
    return [status for status, _, _ in events(db_factory, client_task_id)]


# ------------------------------------------------------------------ business hours
def test_business_days_parse():
    assert parse_days("mon-fri") == frozenset(range(5))
    assert parse_days("sat,sun") == frozenset({5, 6})
    assert parse_days("fri-mon") == frozenset({4, 5, 6, 0})
    for bad in ("", "funday", "mon-xyz"):
        with pytest.raises(ValueError):
            parse_days(bad)


def test_business_hours_follow_the_time_zone():
    registry = registry_for_hours("09:00-18:00", "mon-fri", "Asia/Kolkata")
    hours = BusinessHours(registry.workspace)
    # Tuesday 2026-12-01 04:00 UTC is 09:30 in Kolkata: open. 13:00 UTC is 18:30 there: closed.
    assert hours.is_open(datetime(2026, 12, 1, 4, 0, tzinfo=timezone.utc))
    assert not hours.is_open(datetime(2026, 12, 1, 13, 0, tzinfo=timezone.utc))
    # Friday evening: the next opening is Monday 09:00 Kolkata time.
    friday_night = datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)
    assert hours.next_open(friday_night).astimezone(timezone.utc) == datetime(2026, 12, 7, 3, 30, tzinfo=timezone.utc)


def test_bad_hours_or_time_zone_are_refused(tmp_path):
    base = registry_for(tmp_path).model_dump()
    for change in ({"business_hours": "18:00-09:00"}, {"business_hours": "25:00-26:00"}, {"timezone": "Mars/Base"},
                   {"business_days": "someday"}):
        with pytest.raises(ValidationError):
            Registry.model_validate(base | {"workspace": base["workspace"] | change})


def test_redacting_needs_the_workspace_switch(tmp_path):
    base = registry_for(tmp_path).model_dump()
    base["workflows"][0] |= {"max_hold_minutes": 30, "when_held_too_long": "redact"}
    with pytest.raises(ValidationError, match="redacted_fallback"):
        Registry.model_validate(base)
    Registry.model_validate(base | {"workspace": base["workspace"] | {"redacted_fallback": True}})


def registry_for_hours(hours, days, zone):
    from tests.test_workspace import registry_for as make
    import tempfile
    from pathlib import Path
    registry = make(Path(tempfile.mkdtemp()))
    registry.workspace.business_hours, registry.workspace.business_days, registry.workspace.timezone = hours, days, zone
    return registry


async def test_held_work_is_kept_overnight_instead_of_expiring(harness):
    build, policies, db_factory = harness
    policies["coder"] = TRAINING

    def closed(registry):
        registry.workspace.business_hours = "09:00-18:00"
        registry.workspace.business_days = closed_today()
        registry.workspace.morning_grace_minutes = 90

    app = build(registry_edit=closed)
    async with app.router.lifespan_context(app):
        queue = app.state.queue
        await start(app, "coder")
        queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(queue)
        expire_now(db_factory, "c1")
        queue.reconcile_waiting()
        kept = task(db_factory, "c1")
        assert kept.status == "WAITING_POLICY"
        opening = queue.hours.next_open(now())
        assert kept.expires_at.replace(tzinfo=timezone.utc) == opening + timedelta(minutes=90)
        assert statuses_of(db_factory, "c1").count("HOLD_EXTENDED") == 1


async def test_without_business_hours_held_work_expires_as_before(harness):
    build, policies, db_factory = harness
    policies["coder"] = TRAINING
    app = build()
    async with app.router.lifespan_context(app):
        await start(app, "coder")
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(app.state.queue)
        expire_now(db_factory, "c1")
        app.state.queue.reconcile_waiting()
    assert task(db_factory, "c1").status == "EXPIRED"
    assert "HOLD_EXTENDED" not in statuses_of(db_factory, "c1")


async def test_during_business_hours_held_work_expires(harness):
    build, policies, db_factory = harness
    policies["coder"] = TRAINING
    app = build(registry_edit=always_open)
    async with app.router.lifespan_context(app):
        await start(app, "coder")
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(app.state.queue)
        expire_now(db_factory, "c1")
        app.state.queue.reconcile_waiting()
    assert task(db_factory, "c1").status == "EXPIRED"


# ------------------------------------------------------------------ hold limits
async def test_escalate_marks_overdue_once_and_keeps_waiting(harness):
    build, policies, db_factory = harness
    policies["coder"] = TRAINING
    app = build(registry_edit=limit("ana-review", 5, "escalate"))
    async with app.router.lifespan_context(app):
        queue = app.state.queue
        await start(app, "coder")
        queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(queue)
        queue.reconcile_waiting()
        assert "OVERDUE" not in statuses_of(db_factory, "c1")      # not yet past the limit
        backdate_wait(db_factory, "c1", 6)
        queue.reconcile_waiting()
        queue.reconcile_waiting()
    assert task(db_factory, "c1").status == "WAITING_POLICY"
    assert statuses_of(db_factory, "c1").count("OVERDUE") == 1


async def test_cancel_stops_held_work_with_a_clear_reason(harness):
    build, policies, db_factory = harness
    policies["coder"] = TRAINING
    app = build(registry_edit=limit("ana-review", 5, "cancel"))
    async with app.router.lifespan_context(app):
        await start(app, "coder")
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(app.state.queue)
        backdate_wait(db_factory, "c1", 6)
        app.state.queue.reconcile_waiting()
    stopped = task(db_factory, "c1")
    assert (stopped.status, stopped.reason) == ("CANCELLED", "HOLD_LIMIT_REACHED")


async def test_redacted_copy_is_sent_when_nothing_is_uncertain(harness):
    build, policies, db_factory = harness
    policies["helpdesk"] = TRAINING
    app = build(registry_edit=limit("ben-triage", 5, "redact", redacted=True))
    async with app.router.lifespan_context(app):
        queue = app.state.queue
        await start(app, "helpdesk")
        queue.submit("ben", "ben-triage", "ticket", "t1")
        await drain(queue)
        assert task(db_factory, "t1").status == "WAITING_POLICY"
        backdate_wait(db_factory, "t1", 6)
        queue.reconcile_waiting()
        assert (task(db_factory, "t1").status, task(db_factory, "t1").fallback) == ("QUEUED", "REDACTED")
        await drain(queue)
        sent = task(db_factory, "t1")
        with db_factory() as db:
            receipt = db.get(Receipt, sent.id)
    assert (sent.status, sent.fallback) == ("DELIVERED", "REDACTED")
    assert receipt is not None and receipt.receiver == "helpdesk"
    history = statuses_of(db_factory, "t1")
    assert history[-4:] == ["FALLBACK", "ADMITTED", "REDACTED", "DELIVERED"]
    redaction = [trace for status, _, trace in events(db_factory, "t1") if status == "REDACTED"][0][0]
    assert redaction["check"] == "redaction" and "0 values replaced" in redaction["observed"]


async def test_redacted_copy_is_refused_when_it_holds_a_credential(harness):
    build, policies, db_factory = harness
    policies["coder"] = TRAINING
    app = build(registry_edit=limit("ana-review", 5, "redact", redacted=True))
    async with app.router.lifespan_context(app):
        queue = app.state.queue
        await start(app, "coder")
        queue.submit("ana", "ana-review", "secret-code", "c1")       # contains API_KEY = "..."
        await drain(queue)
        backdate_wait(db_factory, "c1", 6)
        queue.reconcile_waiting()
        await drain(queue)
        refused = task(db_factory, "c1")
        with db_factory() as db:
            assert db.get(Receipt, refused.id) is None                 # nothing reached the receiver
        # The refusal restarts the wait; past the limit again, a person is told instead of trying again.
        backdate_wait(db_factory, "c1", 6)
        with db_factory.begin() as db:
            db.execute(update(TaskEvent).where(TaskEvent.task_id == refused.id, TaskEvent.status == "FALLBACK_REFUSED")
                       .values(at=now() - timedelta(minutes=6)))
        queue.reconcile_waiting()
        queue.reconcile_waiting()
    assert (refused.status, refused.fallback, refused.reason) == ("WAITING_POLICY", None, "FALLBACK_NEEDS_REVIEW")
    history = statuses_of(db_factory, "c1")
    assert history.count("FALLBACK") == 1 and history.count("FALLBACK_REFUSED") == 1
    assert history.count("OVERDUE") == 1 and "DELIVERED" not in history


async def test_redact_falls_back_to_escalation_when_public_data_is_not_allowed(harness):
    build, policies, db_factory = harness
    policies["helpdesk"] = TRAINING

    def edit(registry):
        limit("ben-triage", 5, "redact", redacted=True)(registry)
        registry.rule.public_allowed = False

    app = build(registry_edit=edit)
    async with app.router.lifespan_context(app):
        await start(app, "helpdesk")
        app.state.queue.submit("ben", "ben-triage", "ticket", "t1")
        await drain(app.state.queue)
        backdate_wait(db_factory, "t1", 6)
        app.state.queue.reconcile_waiting()
    history = statuses_of(db_factory, "t1")
    assert "FALLBACK" not in history and history.count("FALLBACK_REFUSED") == 1 and history.count("OVERDUE") == 1
    assert task(db_factory, "t1").status == "WAITING_POLICY"


def test_redaction_never_lets_a_credential_through():
    ok, text, summary = redact_for_fallback('token = "ghp_' + "a" * 36 + '"\nmail me at ana@example.com\n')
    assert not ok and summary["decision"] == "BLOCK"
    ok, text, summary = redact_for_fallback("Write to ana@example.com about card 4111 1111 1111 1111.\n")
    assert ok and "ana@example.com" not in text and "4111" not in text and summary["replaced"] == 2


# ------------------------------------------------------------------ events and the morning briefing
async def test_overdue_and_stopped_work_become_events(harness):
    build, policies, db_factory = harness
    policies["coder"] = TRAINING
    app = build(settings_overrides={"event_hub": True}, registry_edit=limit("ana-review", 5, "escalate"))
    async with app.router.lifespan_context(app):
        integrations = app.state.integrations
        hub = integrations.hub
        await start(app, "coder")
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(app.state.queue)
        backdate_wait(db_factory, "c1", 6)
        app.state.queue.reconcile_waiting()
        await integrations.pump_once()
        await hub.drain()
        overdue = [item for item in hub.recent if item["type"] == "work.overdue"]
    assert len(overdue) == 1
    assert overdue[0]["data"]["overdue"] == 1 and "passed the hold limit" in overdue[0]["data"]["text"]


def test_briefing_is_due_once_within_two_hours_of_opening():
    registry = registry_for_hours("09:00-18:00", "mon-fri", "UTC")
    hours = BusinessHours(registry.workspace)
    tuesday = datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc)
    assert due_briefing(hours, None, at=tuesday).date() == tuesday.date()
    assert due_briefing(hours, tuesday.date(), at=tuesday) is None                 # already sent today
    assert due_briefing(hours, None, at=tuesday.replace(hour=12)) is None          # too long after opening
    assert due_briefing(hours, None, at=tuesday.replace(hour=8)) is None           # not open yet
    assert due_briefing(hours, None, at=datetime(2026, 12, 5, 9, 30, tzinfo=timezone.utc)) is None   # Saturday


async def test_briefing_counts_held_work_and_overnight_keeps(harness):
    build, policies, db_factory = harness
    policies["coder"] = TRAINING
    app = build()
    async with app.router.lifespan_context(app):
        await start(app, "coder")
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(app.state.queue)
        with db_factory.begin() as db:
            task_id = db.scalar(select(Task.id).where(Task.client_task_id == "c1"))
            db.add(TaskEvent(task_id=task_id, status="HOLD_EXTENDED", reason="OUTSIDE_BUSINESS_HOURS"))
        with db_factory() as db:
            summary = briefing(db, app.state.queue.registry, since=now() - timedelta(hours=24))
    assert summary["held"] == 1 and summary["providers"][0] == {"id": "coder", "name": "Coder", "held": 1}
    assert summary["kept_overnight"] == 1
    text = briefing_text(summary, "Test Co")
    assert text.startswith("Good morning. 1 task is waiting in Test Co: Coder (1).") and "kept for you" in text


async def test_briefing_reaches_the_event_hub_at_opening(harness, monkeypatch):
    build, policies, db_factory = harness
    policies["coder"] = TRAINING
    # The test decides when the opening is, so a real opening during setup (just after 00:00 UTC) can't brief first.
    opening, state = now() - timedelta(minutes=5), {"open": False}
    monkeypatch.setattr("privora.tasks.due_briefing",
                        lambda hours, last: opening if state["open"] and last != opening.date() else None)
    app = build(settings_overrides={"event_hub": True}, registry_edit=always_open)
    async with app.router.lifespan_context(app):
        queue, hub = app.state.queue, app.state.integrations.hub
        await start(app, "coder")
        queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(queue)
        state["open"] = True
        queue.reconcile_waiting()
        queue.reconcile_waiting()                                     # only once a day
        await hub.drain()
        briefings = [item for item in hub.recent if item["type"] == "work.briefing"]
    assert len(briefings) == 1 and briefings[0]["data"]["held"] == 1
    assert briefings[0]["data"]["text"].startswith("Good morning. 1 task is waiting")


async def test_continuity_api_reports_settings_and_the_last_day(harness):
    from tests.test_edge_policy_changes import signed_in
    build, policies, db_factory = harness
    policies["coder"] = TRAINING
    app = build(registry_edit=limit("ana-review", 5, "cancel", hours=always_open))
    async with app.router.lifespan_context(app):
        await start(app, "coder")
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(app.state.queue)
        backdate_wait(db_factory, "c1", 6)
        app.state.queue.reconcile_waiting()
        async with signed_in(app) as (http, auth):
            view = (await http.get("/api/continuity", headers=auth)).json()
            held = (await http.get(f"/api/tasks/{task(db_factory, 'c1').id}", headers=auth)).json()
    assert view["business_hours"]["hours"] == "00:00-23:59" and view["open_now"] is True
    assert view["last_24h"]["stopped"] == 1
    review = next(item for item in view["workflows"] if item["id"] == "ana-review")
    assert (review["max_hold_minutes"], review["when_held_too_long"]) == (5, "cancel")
    assert held["status"] == "CANCELLED" and held["fallback"] is None
