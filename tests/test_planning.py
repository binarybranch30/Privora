"""Transition plans, deletion requests and the calendar feed.

A plan is computed from what Privora already stores and changes no decision. A deletion request is drafted from
the receipts (IDs, times, sizes, fingerprints; never content) and sent by a person. The calendar carries dates,
provider names and links only, and the subscription address works only when LIVE_CALENDAR_TOKEN is set.
"""
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from privora import calendar_feed
from privora.db import Receipt, now
from privora.models import Task
from privora.notices import VendorNotice, retroactive_quote
from privora.planning import DeletionRequest, PlanError, draft_deletion, plan, update_deletion
from tests.test_edge_policy_changes import signed_in
from tests.test_reroute import start
from tests.test_workspace import SAFE, TRAINING, drain, harness  # noqa: F401 - harness is a fixture

CALENDAR_TOKEN = "calendar-token-for-tests-only-0001"


def add_notice(db_factory, service_id="coder", days=20, *, outcome="WOULD_HOLD", retroactive=None, readable=True):
    effective = now().date() + timedelta(days=days)
    preview = ({"status": "OK", "url": "https://policy.example/p/coder/new-terms", "outcome": outcome,
                "problems": [{"dimension": "training", "topic": "AI training", "result": "FAIL",
                              "requires": "never or opt-in", "says": "may train", "quotes": ["We may train."]}]
                if outcome == "WOULD_HOLD" else [],
                "changed": [{"dimension": "training", "topic": "AI training", "now": "never", "new": "may train"}],
                "affected": [{"workflow": "ana-review", "name": "Review", "actor": "ana", "actor_name": "Ana",
                              "documents": ["secret.py"]}] if outcome == "WOULD_HOLD" else [],
                "retroactive": retroactive, "sender_verified": False}
               if readable else {"url": "https://policy.example/p/coder/new-terms", "status": "FETCH_FAILED",
                                 "outcome": "UNREADABLE", "sender_verified": False})
    with db_factory.begin() as db:
        row = VendorNotice(id=str(uuid.uuid4()), received_at=now(), source="API", sender="legal@policy.example",
                           sender_domain="policy.example", subject="We're updating our terms", body="Body",
                           service_id=service_id, status="MATCHED", effective_date=effective,
                           effective_quote=f"These terms take effect on {effective.isoformat()}.", links=[],
                           preview=preview)
        db.add(row)
    return row.id, effective


async def deliver_one(app, db_factory):
    """Deliver ana's confidential code to Coder under safe terms, so there is something to ask it to delete."""
    queue = app.state.queue
    await start(app, "coder", "helpdesk")
    queue.submit("ana", "ana-review", "secret-code", "c1")
    await drain(queue)
    with db_factory() as db:
        delivered = db.scalar(select(Task).where(Task.client_task_id == "c1"))
        assert delivered.status == "DELIVERED"
        return delivered.id, db.get(Receipt, delivered.id).input_sha256


def actions(view):
    return {item["id"]: item for item in view["actions"]}


# ------------------------------------------------------------------ plans
async def test_plan_before_a_change_lists_what_to_do(harness):
    build, policies, db_factory = harness
    app = build()
    async with app.router.lifespan_context(app):
        await deliver_one(app, db_factory)
        _, effective = add_notice(db_factory, days=20, retroactive="These changes also apply to content you previously submitted.")
        with db_factory() as db:
            view = plan(db, app.state.queue.registry, "coder")
    assert (view["phase"], view["outcome"], view["days_until"]) == ("BEFORE", "WOULD_HOLD", 20)
    assert view["review_by"] == (effective - timedelta(days=7)).isoformat()
    assert view["retroactive"].startswith("These changes also apply")
    steps = actions(view)
    assert steps["read"]["status"] == "DONE"
    assert steps["opt_out"]["status"] == "TODO" and "No opt-out page is recorded" in steps["opt_out"]["detail"]
    assert steps["alternatives"]["status"] == "TODO" and "Review" in steps["alternatives"]["detail"]
    assert steps["hold_limit"]["status"] == "TODO" and steps["hours"]["status"] == "TODO"
    assert steps["delete"]["status"] == "TODO" and "also cover content sent before" in steps["delete"]["detail"]
    assert steps["deadline"]["status"] == "INFO"
    assert view["already_sent"]["tasks"] == 1 and view["already_sent"]["confidential"] == 1
    assert view["workflows"][0]["id"] == "ana-review" and view["workflows"][0]["actor_name"] == "Ana"


async def test_plan_marks_ready_alternatives_and_limits_done(harness):
    build, policies, db_factory = harness

    def ready(registry):
        registry.workspace.reroute = True
        registry.workspace.business_hours = "09:00-18:00"
        registry.provider("helpdesk").processors = ["ticket_classify", "code_findings"]
        registry.provider("coder").opt_out_url = "https://policy.example/settings/training"
        registry.workflow("ana-review").alternatives = ["helpdesk"]
        registry.workflow("ana-review").max_hold_minutes = 60

    app = build(registry_edit=ready)
    async with app.router.lifespan_context(app):
        await start(app, "coder", "helpdesk")
        add_notice(db_factory, days=10)
        with db_factory() as db:
            view = plan(db, app.state.queue.registry, "coder")
    steps = actions(view)
    assert steps["alternatives"]["status"] == "DONE" and steps["hold_limit"]["status"] == "DONE"
    assert "hours" not in steps and "delete" not in steps            # nothing delivered yet
    assert steps["opt_out"]["link"] == "https://policy.example/settings/training"
    assert view["workflows"][0]["alternatives"] == [{"id": "helpdesk", "name": "Helpdesk", "ready": True,
                                                     "reason": "POLICY_REQUIREMENTS_MET"}]


async def test_plan_when_the_new_terms_couldnt_be_read(harness):
    build, policies, db_factory = harness
    app = build()
    async with app.router.lifespan_context(app):
        await start(app, "coder")
        add_notice(db_factory, readable=False)
        with db_factory() as db:
            view = plan(db, app.state.queue.registry, "coder")
    assert view["outcome"] == "UNKNOWN"
    assert actions(view)["read"]["status"] == "TODO" and "FETCH_FAILED" in actions(view)["read"]["detail"]


async def test_plan_after_the_change_when_work_is_held(harness):
    build, policies, db_factory = harness
    app = build()
    async with app.router.lifespan_context(app):
        await deliver_one(app, db_factory)
        policies["coder"] = TRAINING
        await app.state.refresh("coder")
        app.state.queue.submit("ana", "ana-review", "secret-code", "c2")
        await drain(app.state.queue)
        with db_factory() as db:
            view = plan(db, app.state.queue.registry, "coder")
    assert (view["phase"], view["outcome"]) == ("AFTER", "HOLDING_NOW")
    assert view["traffic"]["held_now"] == 1
    assert actions(view)["opt_out"]["status"] == "TODO" and actions(view)["delete"]["status"] == "TODO"


async def test_plan_for_an_unknown_provider_is_404(harness):
    build, _, db_factory = harness
    app = build()
    async with app.router.lifespan_context(app):
        with db_factory() as db, pytest.raises(PlanError) as problem:
            plan(db, app.state.queue.registry, "nobody")
    assert problem.value.status == 404


# ------------------------------------------------------------------ deletion requests
async def test_deletion_request_lists_receipts_never_content(harness):
    build, policies, db_factory = harness
    app = build()
    async with app.router.lifespan_context(app):
        task_id, digest = await deliver_one(app, db_factory)
        _, effective = add_notice(db_factory)
        with db_factory.begin() as db:
            row = draft_deletion(db, app.state.queue.registry, "coder", created_by="admin", effective=effective)
            body, request_id = row.body, row.id
            assert (row.status, row.task_count, row.task_ids) == ("DRAFT", 1, [task_id])
        with db_factory.begin() as db, pytest.raises(PlanError, match="already exists"):
            draft_deletion(db, app.state.queue.registry, "coder", created_by="admin")
    assert task_id in body and digest in body and effective.isoformat() in body
    assert "abcdef123456" not in body and "API_KEY" not in body       # the delivered document's content
    assert "Article 17" in body and body.rstrip().endswith("Test Co")
    with db_factory.begin() as db:
        sent = update_deletion(db, request_id, status="SENT")
        assert sent.follow_up_on == (sent.sent_at + timedelta(days=30)).date()
    with db_factory.begin() as db, pytest.raises(PlanError, match="Only a draft"):
        update_deletion(db, request_id, body="changed")
    with db_factory.begin() as db:
        assert update_deletion(db, request_id, status="CONFIRMED", note="Confirmed by email").closed_at is not None
    with db_factory.begin() as db, pytest.raises(PlanError, match="can't become"):
        update_deletion(db, request_id, status="SENT")


async def test_nothing_delivered_means_nothing_to_delete(harness):
    build, _, db_factory = harness
    app = build()
    async with app.router.lifespan_context(app):
        await start(app, "coder")
        with db_factory.begin() as db, pytest.raises(PlanError) as problem:
            draft_deletion(db, app.state.queue.registry, "coder", created_by="admin")
    assert problem.value.status == 409


async def test_transition_and_deletion_api(harness):
    build, policies, db_factory = harness
    app = build(settings_overrides={"event_hub": True})
    async with app.router.lifespan_context(app):
        await deliver_one(app, db_factory)
        add_notice(db_factory, days=15)
        async with signed_in(app) as (http, auth):
            listed = (await http.get("/api/transitions", headers=auth)).json()["transitions"]
            detail = (await http.get("/api/transitions/coder", headers=auth)).json()
            missing = await http.get("/api/transitions/nobody", headers=auth)
            drafted = (await http.post("/api/transitions/coder/deletion-requests", headers=auth)).json()
            again = await http.post("/api/transitions/coder/deletion-requests", headers=auth)
            edited = (await http.post(f"/api/deletion-requests/{drafted['id']}", headers=auth,
                                      json={"recipient": "privacy@policy.example"})).json()
            sent = (await http.post(f"/api/deletion-requests/{drafted['id']}", headers=auth, json={"status": "SENT"})).json()
            after = (await http.get("/api/transitions/coder", headers=auth)).json()
            unsigned = await http.post("/api/transitions/coder/deletion-requests")
        await app.state.integrations.hub.drain()
        published = [item for item in app.state.integrations.hub.recent if item["type"] == "deletion.requested"]
    assert [item["service"]["id"] for item in listed] == ["coder"] and listed[0]["days_until"] == 15
    assert detail["outcome"] == "WOULD_HOLD" and missing.status_code == 404
    assert drafted["status"] == "DRAFT" and again.status_code == 409
    assert edited["recipient"] == "privacy@policy.example" and sent["status"] == "SENT" and sent["follow_up_on"]
    assert actions(after)["delete"]["status"] == "DONE"
    assert unsigned.status_code in (401, 403)
    assert len(published) == 1 and published[0]["data"]["requests"] == 1


# ------------------------------------------------------------------ calendar
async def test_calendar_has_the_effective_date_review_deadline_and_follow_up(harness):
    build, policies, db_factory = harness
    app = build(settings_overrides={"notices": True, "calendar_token": CALENDAR_TOKEN})
    async with app.router.lifespan_context(app):
        await deliver_one(app, db_factory)
        notice_id, effective = add_notice(db_factory, days=12)
        with db_factory.begin() as db:
            row = draft_deletion(db, app.state.queue.registry, "coder", created_by="admin")
            update_deletion(db, row.id, status="SENT")
            follow_up = row.follow_up_on
        async with signed_in(app) as (http, auth):
            listed = (await http.get("/api/calendar", headers=auth)).json()
            ics = await http.get("/api/calendar.ics", headers=auth)
        async with signed_in(app) as (http, _):
            anonymous = await http.get("/api/calendar.ics", headers={"Cookie": ""})
        import httpx
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as http:
            subscribed = await http.get(f"/api/calendar/feed.ics?key={CALENDAR_TOKEN}")
            wrong = await http.get("/api/calendar/feed.ics?key=not-the-token-at-all-000000")
            empty = await http.get("/api/calendar/feed.ics")
    kinds = {item["kind"]: item for item in listed["events"]}
    assert kinds["EFFECTIVE"]["date"] == effective.isoformat() and kinds["EFFECTIVE"]["days_until"] == 12
    assert kinds["REVIEW_DEADLINE"]["date"] == (effective - timedelta(days=7)).isoformat()
    assert kinds["DELETION_FOLLOW_UP"]["date"] == follow_up.isoformat()
    assert listed["subscribe"] is True
    assert ics.status_code == 200 and ics.headers["content-type"].startswith("text/calendar")
    body = ics.text
    assert body.startswith("BEGIN:VCALENDAR\r\n") and body.endswith("END:VCALENDAR\r\n")
    assert f"UID:effective-{notice_id}@privora" in body and f"DTSTART;VALUE=DATE:{effective.strftime('%Y%m%d')}" in body
    assert all(len(line.encode()) <= 75 for line in body.split("\r\n"))
    assert "abcdef123456" not in body and "Body" not in body.split("SUMMARY")[0]
    assert anonymous.status_code in (401, 403)
    assert subscribed.status_code == 200 and "BEGIN:VEVENT" in subscribed.text
    assert wrong.status_code == 404 and empty.status_code == 404


async def test_calendar_subscription_is_off_without_a_token(harness):
    import httpx
    build, _, _ = harness
    app = build(settings_overrides={"notices": True})
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as http:
            assert (await http.get("/api/calendar/feed.ics?key=anything-at-all-0000000000")).status_code == 404


def test_ics_escaping_and_folding():
    assert calendar_feed.escape("a,b;c\\d\ne") == "a\\,b\\;c\\\\d\\ne"
    long = "DESCRIPTION:" + "é" * 100
    folded = calendar_feed.fold(long)
    assert all(len(part.encode()) <= 75 for part in folded.split("\r\n"))
    assert folded.replace("\r\n ", "") == long


def test_retroactive_wording_is_quoted():
    assert retroactive_quote("Hi. These terms also apply to content you previously submitted. Bye.") == \
        "These terms also apply to content you previously submitted."
    assert retroactive_quote("We may use past conversations to improve our models.").startswith("We may use past")
    assert retroactive_quote("We keep data for 30 days. We never train on it.") is None


def test_settings_refuse_a_weak_calendar_token():
    from privora.live_config import LiveSettings
    from tests.test_workspace import ADMIN, MCP, TOKENS
    url = "postgresql+psycopg://privora_sandbox:x@localhost/privora_sandbox"
    for token in ("short", ADMIN):
        settings = LiveSettings(url, ADMIN, MCP, frozenset(), workspace="sandbox", actor_tokens=TOKENS, calendar_token=token)
        with pytest.raises(ValueError, match="LIVE_CALENDAR_TOKEN"):
            settings.validate()
