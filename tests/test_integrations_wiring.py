"""The two integration lanes together: events from the hub (privora/events.py, privora/automation.py) reach the
outbound services (privora/integrations/) without anyone handing them over. Each lane's own tests used a stand-in
for the other; this test uses neither stand-in."""
from email import message_from_bytes, policy

from alembic import command
from alembic.config import Config

from integration_harness import CANARIES, DASHBOARD, all_text, held_change, write_canary_documents
from privora import integrations
from privora.app import create_app
from privora.integrations.config import IntegrationSettings
from privora.integrations.devsmtp import Sink
from privora.live_config import LiveSettings
from test_workspace import ADMIN, MCP, SAFE, TOKENS, registry_for


def build(tmp_path, monkeypatch, sink, extra=None, **live):
    url = f"sqlite:///{(tmp_path / 'ws.db').as_posix()}"
    config = Config("alembic.ini")
    config.attributes["database_url"] = url
    command.upgrade(config, "head")
    policies = {"coder": SAFE, "helpdesk": SAFE}

    async def fetch(target, hosts, fixture_ca=""):
        return target, policies[target.split("/p/")[1].split("/")[0]]

    chosen = IntegrationSettings(workspace="sandbox", dashboard_url=DASHBOARD, logs_dir=str(tmp_path / "logs"),
                                 smtp_url=f"smtp://127.0.0.1:{sink.port}", email_from="privora@example.com",
                                 email_to=("owners@example.com",), **(extra or {}))
    monkeypatch.setattr(integrations, "load_settings", lambda _: chosen.validate(other_secrets=[ADMIN, MCP, *TOKENS.values()]))
    settings = LiveSettings(url, ADMIN, MCP, frozenset({"policy.example"}), workspace="sandbox", actor_tokens=TOKENS,
                            dashboard_url=DASHBOARD, **live)
    registry = registry_for(tmp_path)  # creates the vault folder
    write_canary_documents(tmp_path / "vault")
    return create_app(settings, registry, fetch=fetch, schedule=False), policies


def kinds(sink):
    found = {}
    for _, recipients, raw in sink.messages:
        message = message_from_bytes(raw, policy=policy.default)
        found.setdefault(str(message["X-Privora-Kind"]), []).append((recipients, message, raw))
    return found


async def test_a_real_policy_change_reaches_email_through_the_event_hub(tmp_path, monkeypatch):
    with Sink() as sink:
        app, policies = build(tmp_path, monkeypatch, sink, event_hub=True)
        async with app.router.lifespan_context(app):
            hub = app.state.integrations.hub
            assert hub is not None, "LIVE_EVENT_HUB=on builds the hub"
            hub.backoff = (0, 0)
            await held_change(app, policies)  # terms change through the normal monitor path; no event is hand-delivered
            await hub.drain()
            await app.state.outbound.settle()

            sent = kinds(sink)
            assert "review_request" in sent, f"policy.changed should reach the email service; got {sorted(sent)}"
            body = sent["review_request"][0][1].get_body(("plain",)).get_content()
            assert "Coder" in body and DASHBOARD in body
            for _, _, raw in sink.messages:
                text = all_text(raw)
                assert not any(canary in text for canary in CANARIES), "no document text leaves through email"


async def test_with_the_hub_off_outbound_services_receive_nothing(tmp_path, monkeypatch):
    with Sink() as sink:
        app, policies = build(tmp_path, monkeypatch, sink)  # LIVE_EVENT_HUB defaults to off
        async with app.router.lifespan_context(app):
            assert app.state.integrations.hub is None
            await held_change(app, policies)
            await app.state.outbound.settle()
            assert "review_request" not in kinds(sink), "nothing is announced unless the hub is switched on"


async def test_slack_and_spoken_alerts_read_the_hubs_real_events(tmp_path, monkeypatch):
    """The hub nests ids (change: {id}, provider: {id, name}); Slack and the voice used to look for flat fields,
    so Slack never posted and a blocked request was spoken as a Python dict. Real hub, real terms change."""
    import httpx

    posts = []

    def handler(request):
        if request.url.host == "hooks.slack.com":
            posts.append(request.read())
            return httpx.Response(200, text="ok")
        return httpx.Response(200, content=b"ID3", headers={"content-type": "audio/mpeg"})

    with Sink() as sink:
        app, policies = build(tmp_path, monkeypatch, sink, event_hub=True,
                              extra={"slack_webhook": "https://hooks.slack.com/services/T000/B000/XXXX",
                                     "elevenlabs_api_key": "el-test-key-not-real-0000"})
        async with app.router.lifespan_context(app):
            hub = app.state.integrations.hub
            hub.backoff = (0, 0)
            app.state.outbound.set_transport(httpx.MockTransport(handler))
            await held_change(app, policies)
            await hub.drain()
            await app.state.outbound.settle()
            assert posts, "a real policy.changed event reaches Slack"
            assert b"Coder" in posts[0]

            # A blocked-work event as the hub builds it is spoken with the service's name and the count.
            app.state.outbound.alerts.on_event({"id": "evt-b", "type": "work.blocked", "at": None, "link": None,
                                                "data": {"provider": {"id": "coder", "name": "Coder"}, "blocked": 2,
                                                         "reason": "X", "tasks": ["t1", "t2"]}})
            sentence = app.state.outbound.alerts.events["event-evt-b"]["text"]
            assert sentence == "2 requests to Coder were blocked.", sentence
            assert "{" not in sentence
