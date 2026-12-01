"""I1 event hub: typed, signed outgoing events that never affect a decision and never carry document text."""
import asyncio
import json
import time

import httpx
import pytest
from sqlalchemy import select

from privora import events
from privora.events import EventHub, IntegrationDelivery, Webhook, encode, parse_webhooks, sign, verify
from privora.live_config import LiveSettings
from tests.integration_support import (DOCUMENT_TEXTS, HOOK_SECRET, MUTATE, SAFE, TRAINING, drain, running, statuses,
                                       workspace)  # noqa: F401  (fixture)

HOOKS = f"ops|https://hooks.ops.example/privora|*|{HOOK_SECRET};held|https://held.example/in|work.held,work.released|{HOOK_SECRET}"
ENVELOPE_KEYS = {"id", "type", "workspace", "at", "data", "link"}


# ------------------------------------------------------------------ configuration and signatures
def test_webhook_settings_are_parsed_and_checked():
    hooks = parse_webhooks(HOOKS)
    assert [hook.name for hook in hooks] == ["ops", "held"]
    assert hooks[0].wants("policy.changed") and not hooks[0].wants("test")       # * means every real event
    assert hooks[1].wants("work.held") and not hooks[1].wants("policy.changed")
    assert hooks[0].host == "hooks.ops.example"
    assert "whsec" not in repr(hooks[0]) and "hooks.ops" not in repr(hooks[0])  # neither secret nor URL in repr
    assert parse_webhooks("") == ()
    parse_webhooks(f"local|http://127.0.0.1:3150/hook|test|{HOOK_SECRET}")       # plain HTTP on this machine only

    bad = {
        "missing parts": "ops|https://x.example/a|work.held",
        "plain http elsewhere": f"ops|http://x.example/a|work.held|{HOOK_SECRET}",
        "unknown event": f"ops|https://x.example/a|work.exploded|{HOOK_SECRET}",
        "short secret": "ops|https://x.example/a|work.held|short",
        "bad name": f"Ops Team|https://x.example/a|work.held|{HOOK_SECRET}",
        "reserved name": f"alert-webhook|https://x.example/a|work.held|{HOOK_SECRET}",
        "duplicate": f"a|https://x.example/a|work.held|{HOOK_SECRET};a|https://y.example/b|work.held|{HOOK_SECRET}",
        "no events": f"ops|https://x.example/a||{HOOK_SECRET}",
    }
    for case, spec in bad.items():
        with pytest.raises(ValueError) as problem:
            parse_webhooks(spec)
        assert HOOK_SECRET not in str(problem.value) and "x.example/a" not in str(problem.value), case


def test_signatures_verify_and_survive_reserialisation():
    envelope = {"id": "1", "type": "test", "workspace": "sandbox", "at": "2026-12-01T00:00:00Z",
                "data": {"text": "Café → naïve “quotes”", "n": 3, "items": [1, None, True]}, "link": None}
    body = encode(envelope)
    header = sign(HOOK_SECRET, body)
    assert header.startswith("sha256=") and len(header) == 7 + 64
    assert verify(HOOK_SECRET, body, header)
    assert not verify(HOOK_SECRET, body + b" ", header)
    assert not verify("another-secret-0123456789", body, header)
    assert not verify(HOOK_SECRET, body, "")
    # A receiver that parses then re-serialises compactly (n8n's JSON.stringify) gets the same bytes.
    assert json.dumps(json.loads(body), separators=(",", ":"), ensure_ascii=False).encode() == body


def test_event_data_never_keeps_document_text_keys_and_is_bounded():
    hub = EventHub(workspace="sandbox", dashboard_url="https://privora.example")
    envelope = hub.envelope("work.blocked", {"provider": {"id": "x"}, "content": "SECRET", "nested": {"body": "SECRET",
                                             "document_text": "SECRET", "ok": "x" * 5000}, "list": list(range(500))})
    assert set(envelope) == ENVELOPE_KEYS and envelope["workspace"] == "sandbox"
    text = json.dumps(envelope)
    assert "SECRET" not in text
    assert len(envelope["data"]["nested"]["ok"]) <= 600 and len(envelope["data"]["list"]) == 50
    with pytest.raises(ValueError):
        hub.envelope("not.a.type", {})


def test_settings_load_the_integration_switches(tmp_path, monkeypatch):
    base = ("LIVE_WORKSPACE=sandbox\nLIVE_DATABASE_URL=postgresql+psycopg://privora_sandbox:x@localhost/privora_sandbox\n"
            "LIVE_ADMIN_SECRET=admin-secret-that-is-long-enough-1\nLIVE_MCP_SECRET=mcp-secret-that-is-long-enough-12\n")
    config = tmp_path / ".env.sandbox"
    monkeypatch.setenv("PRIVORA_LIVE_CONFIG", str(config))
    config.write_text(base)
    settings = LiveSettings.load()
    assert not settings.event_hub and not settings.automation_tokens and not settings.notices and settings.webhooks == ""
    config.write_text(base + f"LIVE_EVENT_HUB=on\nLIVE_WEBHOOKS={HOOKS}\nLIVE_AUTOMATION_TOKENS=1\nLIVE_NOTICES=true\n"
                             "LIVE_NOTICE_SENDERS=coder=coder.example\nLIVE_SMTP_URL=smtp://127.0.0.1:3155\n")
    settings = LiveSettings.load()
    assert settings.event_hub and settings.automation_tokens and settings.notices and settings.smtp_url
    assert HOOK_SECRET not in repr(settings) and "smtp://" not in repr(settings)
    config.write_text(base + "LIVE_WEBHOOKS=ops|https://x.example/a|nope|" + HOOK_SECRET + "\n")
    with pytest.raises(ValueError, match="unknown event types"):
        LiveSettings.load()
    config.write_text(base + "LIVE_NOTICE_IMAP=imap://user:pw@mail.example/INBOX\n")
    with pytest.raises(ValueError, match="imaps://"):
        LiveSettings.load()


# ------------------------------------------------------------------ off by default
async def test_with_the_hub_off_nothing_is_published(workspace):
    build, pages, hooks, db_factory = workspace
    app = build(webhooks=HOOKS)            # configured, but LIVE_EVENT_HUB is off
    async with running(app) as http:
        assert app.state.integrations.hub is None and events.current() is None
        await app.state.refresh("coder")
        pages.text["https://coder.example/legal/privacy"] = TRAINING
        await app.state.refresh("coder")
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(app)
        assert hooks.requests == []
        overview = (await http.get("/api/integrations")).json()
        assert overview["event_hub"] == {"enabled": False}
        assert [hook["name"] for hook in overview["webhooks"]] == ["ops", "held"]
        assert (await http.post("/api/integrations/test", json={"target": "ops"}, headers=MUTATE)).status_code == 409


# ------------------------------------------------------------------ the full story, signed
async def test_policy_change_hold_and_release_are_published_signed(workspace):
    build, pages, hooks, db_factory = workspace
    app = build(event_hub=True, webhooks=HOOKS)
    received = []
    events.subscribe(received.append)
    try:
        async with running(app):
            refresh, queue = app.state.refresh, app.state.queue
            await refresh("coder")
            await refresh("helpdesk")
            await drain(app)
            assert hooks.requests == []          # first readings that meet the rule are not news

            pages.text["https://coder.example/legal/privacy"] = TRAINING
            change_id = (await refresh("coder"))["change_id"]
            queue.submit("ana", "ana-review", "secret-code", "c1")
            queue.submit("ana", "ana-public", "public-note", "p1")
            queue.submit("ben", "ben-triage", "ticket", "t1")
            await drain(app)
            assert statuses(db_factory)["c1"][0] == "WAITING_POLICY"

            pages.text["https://coder.example/legal/privacy"] = SAFE
            await refresh("coder")
            await drain(app)
            await drain(app)
            assert statuses(db_factory)["c1"][0] == "DELIVERED"
    finally:
        events.unsubscribe(received.append)

    ops = hooks.events("hooks.ops.example")
    for kind in ("policy.changed", "review.needed", "work.held", "review.approved", "work.released"):
        assert kind in ops, (kind, ops)
    assert set(hooks.events("held.example")) == {"work.held", "work.released"}

    for request in hooks.requests:
        assert verify(HOOK_SECRET, request.content, request.headers["x-privora-signature"])
        envelope = json.loads(request.content)
        assert set(envelope) == ENVELOPE_KEYS
        assert request.headers["x-privora-event"] == envelope["type"]
        assert request.headers["x-privora-event-id"] == envelope["id"]
        assert envelope["workspace"] == "sandbox" and envelope["at"].endswith("Z")
        assert envelope["data"]["text"]

    changed = hooks.bodies("hooks.ops.example", "policy.changed")[0]
    assert changed["data"]["service"] == {"id": "coder", "name": "Coder"}
    assert changed["data"]["what_changed"][0]["topic"] == "AI training"
    assert "train" in changed["data"]["what_changed"][0]["quotes"][0]
    assert changed["link"] == f"https://privora.example/#/sandbox/changes/{change_id}"
    held = hooks.bodies("held.example", "work.held")[0]
    assert held["data"]["held_tasks"] == 1 and held["data"]["change"]["id"] == change_id
    assert "holding 1 confidential task for Coder" in held["data"]["text"]
    released = hooks.bodies("held.example", "work.released")[0]
    assert released["data"]["released"] == 1 and released["data"]["provider"]["id"] == "coder"

    # In-process subscribers saw the same envelopes.
    assert {item["type"] for item in received} >= {"policy.changed", "work.held", "work.released"}

    # Delivery log: one row per event and webhook, all delivered at the first attempt.
    with db_factory() as db:
        rows = list(db.scalars(select(IntegrationDelivery)))
    assert len(rows) == len(hooks.requests) and all(row.status == "DELIVERED" and row.attempts == 1 for row in rows)


async def test_no_event_body_ever_contains_document_text(workspace):
    build, pages, hooks, db_factory = workspace
    app = build(event_hub=True, webhooks=HOOKS)
    received = []
    events.subscribe(received.append)
    try:
        async with running(app) as http:
            await app.state.refresh("coder")
            await app.state.refresh("helpdesk")
            for key in ("coder", "helpdesk"):
                url = "https://coder.example/legal/privacy" if key == "coder" else "https://help.example/privacy"
                pages.text[url] = TRAINING
                await app.state.refresh(key)
            for n in range(3):
                app.state.queue.submit("ana", "ana-review", "secret-code", f"c{n}")
                app.state.queue.submit("ana", "ana-public", "public-note", f"p{n}")
                app.state.queue.submit("ben", "ben-triage", "ticket", f"t{n}")
            await drain(app)
            await http.post("/api/sanitize/preview", headers=MUTATE,
                            json={"text": "password=hunter2-synthetic AKIAIOSFODNN7EXAMPLE token sk_live_51synthetic"})
            await http.post("/api/integrations/test", json={"target": "ops"}, headers=MUTATE)
            for key, url in (("coder", "https://coder.example/legal/privacy"), ("helpdesk", "https://help.example/privacy")):
                pages.text[url] = SAFE
                await app.state.refresh(key)
            await drain(app)
            await drain(app)
            assert {value[0] for value in statuses(db_factory).values()} == {"DELIVERED"}
    finally:
        events.unsubscribe(received.append)
    bodies = [request.content.decode() for request in hooks.requests] + [json.dumps(item) for item in received]
    assert len(bodies) > 10
    for body in bodies:
        for text in DOCUMENT_TEXTS + ("hunter2", "AKIAIOSFODNN7EXAMPLE", "sk_live_51synthetic"):
            assert text not in body
        parsed = json.loads(body)
        assert not ({"content", "body", "document_text"} & set(_keys(parsed)))


def _keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from _keys(item)


# ------------------------------------------------------------------ delivery: retries, failures, decisions
async def test_retries_happen_and_stop(workspace):
    build, pages, hooks, db_factory = workspace
    app = build(event_hub=True, webhooks=f"ops|https://hooks.ops.example/privora|test|{HOOK_SECRET}")
    answers = iter([503, 500, 200])
    hooks.respond = lambda request: next(answers)
    async with running(app) as http:
        result = (await http.post("/api/integrations/test", json={"target": "ops"}, headers=MUTATE)).json()
        assert result == {"delivered": True, "status": 200, "error": None}
        assert [r.headers["x-privora-attempt"] for r in hooks.requests] == ["1", "2", "3"]
        assert len({r.headers["x-privora-event-id"] for r in hooks.requests}) == 1      # same event id on every try

        hooks.requests.clear()
        hooks.respond = lambda request: 500
        result = (await http.post("/api/integrations/test", json={"target": "ops"}, headers=MUTATE)).json()
        assert result == {"delivered": False, "status": 500, "error": "HTTP 500"} and len(hooks.requests) == 3

        hooks.requests.clear()
        hooks.respond = lambda request: 404                  # a client error is final: no retry
        result = (await http.post("/api/integrations/test", json={"target": "ops"}, headers=MUTATE)).json()
        assert result["delivered"] is False and result["status"] == 404 and len(hooks.requests) == 1

        hooks.requests.clear()
        hooks.respond = lambda request: httpx.ConnectError("refused", request=request)
        result = (await http.post("/api/integrations/test", json={"target": "ops"}, headers=MUTATE)).json()
        assert result == {"delivered": False, "status": None, "error": "ConnectError"} and len(hooks.requests) == 3

        overview = (await http.get("/api/integrations")).json()
        ops = overview["webhooks"][0]
        assert ops["name"] == "ops" and ops["host"] == "hooks.ops.example" and ops["events"] == ["test"]
        assert ops["last"]["status"] == "FAILED" and ops["last"]["error"] == "ConnectError"
        assert [row["status"] for row in overview["deliveries"]] == ["FAILED", "FAILED", "FAILED", "DELIVERED"]
        assert [row["attempts"] for row in overview["deliveries"]] == [3, 1, 3, 3]
        text = json.dumps(overview)
        assert HOOK_SECRET not in text and "/privora" not in text            # neither the secret nor the URL path

        assert (await http.post("/api/integrations/test", json={"target": "nobody"}, headers=MUTATE)).status_code == 404
        assert (await http.post("/api/integrations/test", json={"target": "ops"})).status_code == 403


async def test_a_dead_webhook_never_delays_a_decision(workspace):
    build, pages, hooks, db_factory = workspace
    app = build(event_hub=True, webhooks=HOOKS)

    async def hang(request):
        await asyncio.sleep(3600)
        return 200
    hooks.respond = hang
    async with running(app):
        hub = app.state.integrations.hub
        await app.state.refresh("coder")
        started = time.monotonic()
        pages.text["https://coder.example/legal/privacy"] = TRAINING
        await app.state.refresh("coder")                       # publishes policy.changed and review.needed
        for n in range(5):
            app.state.queue.submit("ana", "ana-review", "secret-code", f"c{n}")
            app.state.queue.submit("ana", "ana-public", "public-note", f"p{n}")
        for _ in range(20):
            if not await app.state.queue.process_next():
                break
        elapsed = time.monotonic() - started
        assert elapsed < 5, elapsed
        state = statuses(db_factory)
        assert all(state[f"c{n}"][0] == "WAITING_POLICY" and state[f"p{n}"][0] == "DELIVERED" for n in range(5))
        await asyncio.sleep(0.05)
        assert hub.inflight                                     # the deliveries are still hanging, separately
        for task in list(hub.inflight):
            task.cancel()


async def test_legacy_alert_webhook_is_a_work_held_subscriber(workspace):
    build, pages, hooks, db_factory = workspace
    app = build(event_hub=True, alert_webhook="https://hooks.legacy.example/alert")
    async with running(app) as http:
        await app.state.refresh("coder")
        pages.text["https://coder.example/legal/privacy"] = TRAINING
        change_id = (await app.state.refresh("coder"))["change_id"]
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(app)
        overview = (await http.get("/api/integrations")).json()
    assert hooks.events("hooks.legacy.example") == ["work.held"]
    request = hooks.requests[0]
    assert "x-privora-signature" not in request.headers              # it never had a secret
    message = json.loads(request.content)
    assert message["event"] == "work_held" and message["held_tasks"] == 1
    assert message["provider"] == {"id": "coder", "name": "Coder"} and message["change"]["id"] == change_id
    assert message["link"] == f"https://privora.example/#/sandbox/changes/{change_id}"
    assert [hook["name"] for hook in overview["webhooks"]] == ["alert-webhook"]
    assert overview["webhooks"][0]["last"]["status"] == "DELIVERED"


# ------------------------------------------------------------------ the other event types
async def test_reviews_rules_outages_and_autopilot_are_published(workspace):
    build, pages, hooks, db_factory = workspace
    app = build(event_hub=True, webhooks=f"ops|https://hooks.ops.example/privora|*|{HOOK_SECRET}")
    async with running(app) as http:
        await app.state.refresh("coder")
        await app.state.refresh("helpdesk")
        pages.text["https://coder.example/legal/privacy"] = TRAINING
        await app.state.refresh("coder")
        assert (await http.post("/api/services/coder/review", headers=MUTATE,
                                json={"version": 2, "evidence": "Enterprise agreement section 4 forbids training."})).status_code == 200
        assert (await http.post("/api/services/coder/revoke", headers=MUTATE,
                                json={"reason": "The agreement was terminated this week."})).status_code == 200
        rule = {"training": ["PROHIBITED", "OPT_IN"], "retention_max_days": 7, "sharing": ["NONE", "SERVICE_PROVIDERS_ONLY"],
                "human_review": ["NONE", "ABUSE_ONLY"], "reason": "Retention must be a week at most now."}
        assert (await http.post("/api/rules", json=rule, headers=MUTATE)).status_code == 200
        pages.text["https://help.example/privacy"] = None
        await app.state.refresh("helpdesk")
        await app.state.refresh("helpdesk")            # still failing: no second event
        await http.post("/api/sanitize/preview", headers=MUTATE,
                        json={"text": "password=wJalrXUtnFEMI-synthetic AKIAIOSFODNN7EXAMPLE", "rules": {"credential": "block"}})
        await drain(app)
    kinds = hooks.events()
    assert kinds.count("policy.unreadable") == 1
    for kind in ("review.approved", "approval.withdrawn", "rule.changed", "autopilot.blocked"):
        assert kind in kinds, (kind, kinds)
    approved = [body for body in hooks.bodies(event="review.approved") if body["data"]["origin"] == "ADMIN_REVIEW"][0]
    assert approved["data"]["version"] == 2 and "evidence" not in json.dumps(approved).lower().replace("written evidence", "")
    withdrawn = hooks.bodies(event="approval.withdrawn")
    assert {item["data"]["by"] for item in withdrawn} >= {"reviewer", "rule"}
    rule_changed = hooks.bodies(event="rule.changed")[0]["data"]
    assert rule_changed["version"] == 2 and rule_changed["approvals_withdrawn"] >= 1
    unreadable = hooks.bodies(event="policy.unreadable")[0]["data"]
    assert unreadable["service"]["id"] == "helpdesk" and unreadable["status"] == "POLICY_UNAVAILABLE"
    blocked = hooks.bodies(event="autopilot.blocked")[0]["data"]
    assert blocked["enforcement"] == "preview" and "wJalrXUtnFEMI" not in json.dumps(blocked)


async def test_subscribers_cannot_break_the_hub(workspace):
    build, pages, hooks, db_factory = workspace
    app = build(event_hub=True)
    seen, async_seen = [], []

    def broken(envelope):
        raise RuntimeError("subscriber bug")

    async def collector(envelope):
        async_seen.append(envelope["type"])

    events.subscribe(broken)
    events.subscribe(seen.append)
    events.subscribe(collector)
    try:
        async with running(app, login=False):
            events.publish("test", {"text": "hello"})
            events.publish("no.such.type", {"text": "dropped"})        # logged, never raised
            events.publish("test", "not a dict")                        # logged, never raised
            await app.state.integrations.hub.drain()
        events.publish("test", {"text": "after shutdown"})              # no hub: a no-op
    finally:
        for handler in (broken, seen.append, collector):
            events.unsubscribe(handler)
    assert [item["type"] for item in seen] == ["test"] and async_seen == ["test"]
    assert events.current() is None


async def test_the_hub_drops_events_rather_than_block_when_its_queue_is_full(monkeypatch):
    monkeypatch.setattr(events, "QUEUE_LIMIT", 2)
    hub = EventHub(workspace="sandbox", webhooks=(Webhook("ops", "https://hooks.example/x", frozenset({"*"}), HOOK_SECRET),),
                   transport=httpx.MockTransport(lambda request: httpx.Response(200)))
    await hub.start()
    try:
        hub.runner.cancel()                     # nothing consumes the queue
        for _ in range(5):
            hub.publish("test", {"text": "x"})
        assert hub.queue.qsize() == 2 and hub.dropped == 3
    finally:
        hub.queue = None
        await hub.stop(timeout=1)


async def test_drain_returns_when_a_finished_delivery_was_never_forgotten():
    """A finished task still in `inflight` (its done-callback not yet run) made `drain` spin forever without yielding,
    so even this timeout could not fire. `drain` now forgets finished tasks itself; see EventHub._prune."""
    hub = events.EventHub(workspace="sandbox")
    await hub.start()
    try:
        async def done():
            return None

        finished = asyncio.create_task(done())
        await finished
        hub.inflight.add(finished)                      # as if its discard callback had been lost
        await asyncio.wait_for(hub.drain(), timeout=2)  # used to spin until the CI job was cancelled
        assert not hub.inflight
    finally:
        await hub.stop()
