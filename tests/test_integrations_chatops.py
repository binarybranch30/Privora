"""I7 · the read-only "Ask Privora" tool server, and I9 · Slack chat-ops with signed callbacks."""
import json
import time
from urllib.parse import urlencode

import httpx
import pytest
from sqlalchemy import func, select

from integration_harness import ADMIN, MCP, TOKENS, anonymous, event, held_change, signed_in, stack  # noqa: F401 - fixture
from privora.db import Service
from privora.integrations import voice_agent
from privora.integrations.config import IntegrationSettings
from privora.integrations.devsmtp import Sink
from privora.integrations.slack import blocks_for, sign, slack_response_url, verify, SignatureError
from privora.live_models import LiveReview
from privora.models import Task

AGENT = "voice-agent-token-for-tests-0001"
SLACK_SECRET = "slack-signing-secret-for-tests"


def snapshot(db_factory):
    """Everything a read-only tool must never change."""
    with db_factory() as db:
        return (db.scalar(select(func.count()).select_from(LiveReview)),
                sorted((t.client_task_id, t.status) for t in db.scalars(select(Task))),
                [(s.id, s.status, s.approved_version, s.current_version) for s in db.scalars(select(Service).order_by(Service.id))])


async def ask(http, tool, **body):
    response = await http.post(f"/api/voice-agent/tools/{tool}", json=body)
    assert response.status_code == 200, response.text
    return response.json()


async def test_voice_agent_answers_five_questions_and_never_acts(stack):
    build, policies, db_factory = stack
    app = build(voice_agent_token=AGENT)
    async with app.router.lifespan_context(app), anonymous(app, {"Authorization": "Bearer " + AGENT}) as agent:
        change_id = await held_change(app, policies)
        before = snapshot(db_factory)

        # 1. "How are things?"
        status = await ask(agent, "status")
        assert status["say"].startswith("Privora watches 2 services; 1 is approved. 1 confidential request is held.")
        assert "Not approved now: Coder." in status["say"]
        # 2. "What's held?"
        held = await ask(agent, "held_work")
        assert held["say"] == "1 request is held. secret.py to Coder, from Ana: 1."
        # 3. "What changed last?"
        last = await ask(agent, "last_change", service="coder")
        assert last["data"]["change_id"] == change_id and last["data"]["previous_version"] == 1
        assert 'Their terms now say: "We may use customer content to train and improve our models."' in last["say"]
        assert last["link"].endswith(f"/#/sandbox/changes/{change_id}")
        # 4. "Why was Ana's code held?" -> the clause and the rule.
        why = await ask(agent, "why_held", person="ana")
        assert why["say"] == ("Ana's request to send secret.py to Coder is held. AI training: the rule, version 1, requires "
                              "never used for training or only with opt-in consent; the terms, version 2, say may be used for training. "
                              'Their words: "We may use customer content to train and improve our models."')
        assert why["data"]["steps"][0]["check"] == "training" and why["data"]["rule_version"] == 1
        # 5. "What has Coder already received?"
        radius = await ask(agent, "blast_radius", service="Coder")
        assert radius["say"] == ("Coder has received 3 deliveries, 2 of them confidential. Under terms that no longer apply: "
                                 "2 documents from Ana. 1 request is held now.")

        # Asking it to act is refused, with the way to do it.
        refusal = await ask(agent, "request_action", action="approve Coder's new terms")
        assert refusal["refused"] and "can't approve" in refusal["say"] and "dashboard" in refusal["say"]
        for name in ("approve", "cancel", "revoke", "review", "rules"):
            response = await agent.post(f"/api/voice-agent/tools/{name}", json={"service": "coder", "version": 2,
                                                                                "evidence": "I approve this by voice"})
            assert response.status_code == 404 and response.json()["detail"]["refused"]
        assert (await agent.get("/api/voice-agent/tools")).json()["read_only"]

        # Unclear names get a question back, not a guess.
        assert (await ask(agent, "why_held", person="zed"))["say"].startswith("I couldn't find one person called zed")
        assert (await ask(agent, "held_work", service="nobody"))["say"].startswith("I couldn't find one service")
        assert (await ask(agent, "why_held", person="ben"))["say"].startswith("Nothing matching that is held")
        assert (await agent.post("/api/voice-agent/tools/status", content=b"not json",
                                 headers={"content-type": "application/json"})).status_code == 422
        assert snapshot(db_factory) == before                                     # nothing changed

        # The token opens only these tools: not the dashboard, not MCP, not with a wrong value.
        assert (await agent.get("/api/overview")).status_code == 401
        assert (await agent.post("/mcp/", json={})).status_code == 401
        async with anonymous(app, {"Authorization": "Bearer " + AGENT[:-1] + "x"}) as wrong:
            assert (await wrong.post("/api/voice-agent/tools/status", json={})).status_code == 401
        async with signed_in(app) as admin:                                        # an admin cookie isn't the token either
            assert (await admin.post("/api/voice-agent/tools/status", json={})).status_code == 401


async def test_voice_agent_is_off_by_default_and_rate_limited(stack, monkeypatch):
    build, _, _ = stack
    app = build()
    async with app.router.lifespan_context(app), anonymous(app, {"Authorization": "Bearer " + AGENT}) as agent:
        assert (await agent.post("/api/voice-agent/tools/status", json={})).status_code == 404
        assert (await agent.get("/api/voice-agent/tools")).status_code == 404
    monkeypatch.setattr(voice_agent, "RATE_PER_MINUTE", 3)
    app = build(voice_agent_token=AGENT)
    async with app.router.lifespan_context(app), anonymous(app, {"Authorization": "Bearer " + AGENT}) as agent:
        codes = [(await agent.post("/api/voice-agent/tools/status", json={})).status_code for _ in range(4)]
        assert codes == [200, 200, 200, 429]


def test_voice_agent_token_must_be_strong_and_unique():
    with pytest.raises(ValueError, match="at least 24"):
        IntegrationSettings(voice_agent_token="short").validate()
    with pytest.raises(ValueError, match="differ"):
        IntegrationSettings(voice_agent_token=ADMIN + "x").validate(other_secrets=[ADMIN + "x", MCP])
    with pytest.raises(ValueError, match="differ"):
        IntegrationSettings(voice_agent_token=TOKENS["ana"]).validate(other_secrets=list(TOKENS.values()))


# ------------------------------------------------------------------------ Slack
def signed(body, secret=SLACK_SECRET, at=None):
    stamp = str(int(at if at is not None else time.time()))
    return {"x-slack-request-timestamp": stamp, "x-slack-signature": sign(secret, stamp, body),
            "content-type": "application/x-www-form-urlencoded"}


def click(action_id, change_id, *, user="U012ABCDEF", workspace="sandbox", action_ts="1700000000.000100",
          response_url="https://hooks.slack.com/actions/T000/1/abc"):
    payload = {"type": "block_actions", "user": {"id": user, "username": "riya"}, "team": {"id": "T000"},
               "response_url": response_url, "trigger_id": "1.2.3",
               "actions": [{"action_id": action_id, "action_ts": action_ts,
                            "value": json.dumps({"change_id": change_id, "workspace": workspace})}]}
    return urlencode({"payload": json.dumps(payload)}).encode()


class Slack:
    def __init__(self):
        self.posts = []

    def __call__(self, request):
        self.posts.append((str(request.url), json.loads(request.content)))
        return httpx.Response(200, text="ok")


async def test_slack_posts_a_change_with_three_buttons_and_none_approves(stack):
    build, policies, _ = stack
    slack = Slack()
    app = build(slack_webhook="https://hooks.slack.com/services/T000/B000/XXXX", transport=httpx.MockTransport(slack))
    async with app.router.lifespan_context(app), signed_in(app) as http:
        change_id = await held_change(app, policies)
        hub = app.state.outbound
        hub.handle(event("policy.changed", change_id=change_id))
        hub.handle(event("policy.changed", change_id=change_id, event_id="evt-2"))
        await hub.settle()
        assert len(slack.posts) == 1
        url, message = slack.posts[0]
        assert url == "https://hooks.slack.com/services/T000/B000/XXXX"
        buttons = next(block for block in message["blocks"] if block["type"] == "actions")["elements"]
        assert [b["action_id"] for b in buttons] == ["privora_open", "privora_keep_held", "privora_request_approval"]
        assert buttons[0]["url"] == f"https://privora.example/#/sandbox/changes/{change_id}"
        assert not any("approve" == b["action_id"].split("_")[-1] for b in buttons)
        assert "1 request is held" in json.dumps(message)
        assert (await http.post("/api/integrations/slack/post", json={"change_id": change_id})).json() == {"posted": True}
        assert len(slack.posts) == 2
        # The interactive endpoint is closed without a signing secret.
        async with anonymous(app) as slack_client:
            body = click("privora_keep_held", change_id)
            assert (await slack_client.post("/api/integrations/slack/actions", content=body, headers=signed(body))).status_code == 404


async def test_slack_clicks_are_verified_recorded_and_never_approve(stack, tmp_path):
    build, policies, db_factory = stack
    slack = Slack()
    with Sink() as sink:
        app = build(slack_webhook="https://hooks.slack.com/services/T/B/X", slack_signing_secret=SLACK_SECRET,
                    smtp_url=f"smtp://127.0.0.1:{sink.port}", email_from="privora@example.com", email_to=("owners@example.com",),
                    transport=httpx.MockTransport(slack))
        async with app.router.lifespan_context(app), anonymous(app) as client, signed_in(app) as admin:
            change_id = await held_change(app, policies)
            before = snapshot(db_factory)
            post = lambda body, headers: client.post("/api/integrations/slack/actions", content=body, headers=headers)  # noqa: E731

            body = click("privora_keep_held", change_id)
            assert (await post(body, {"content-type": "application/x-www-form-urlencoded"})).status_code == 401   # unsigned
            assert (await post(body, signed(body, secret="another-secret-entirely"))).status_code == 401
            assert (await post(body, signed(body, at=time.time() - 301))).status_code == 401                     # replayed later
            assert (await post(body + b"&x=1", signed(body))).status_code == 401                                 # tampered

            response = await post(body, signed(body))
            assert response.status_code == 200 and response.json()["recorded"] == "KEPT_HELD"
            assert (await post(body, signed(body))).status_code == 200                                           # Slack retry
            approval = click("privora_request_approval", change_id, action_ts="1700000001.0002")
            assert (await post(approval, signed(approval))).json()["recorded"] == "APPROVAL_REQUESTED"
            opened = click("privora_open", change_id, action_ts="1700000002.0003", response_url="https://evil.example/x")
            assert (await post(opened, signed(opened))).json()["recorded"] == "OPENED"
            await app.state.outbound.settle()

            for bad in (click("privora_approve", change_id), click("privora_keep_held", 999),
                        click("privora_keep_held", change_id, workspace="production"), click("privora_keep_held", change_id, user="not a user"),
                        b"payload=%7Bnot-json", b"nothing=here"):
                assert (await post(bad, signed(bad))).status_code == 400, bad

            history = (await admin.get("/api/integrations/slack")).json()["actions"]
            assert [item["action"] for item in history] == ["OPENED", "APPROVAL_REQUESTED", "KEPT_HELD"]
            assert all(item["slack_user_id"] == "U012ABCDEF" and item["approved"] is False for item in history)
            logged = [json.loads(line) for line in (tmp_path / "logs" / "sandbox-chatops.jsonl").read_text().splitlines()]
            assert [item["action"] for item in logged] == ["KEPT_HELD", "APPROVAL_REQUESTED", "OPENED"]

            replies = [message["text"] for url, message in slack.posts if url.startswith("https://hooks.slack.com/actions/")]
            assert len(replies) == 2 and "keep this work held" in replies[0]
            assert "sign in to Privora and write their evidence" in replies[1] and "(reviewers were emailed)" in replies[1]
            assert not any(url.startswith("https://evil.example") for url, _ in slack.posts)
            assert len(sink.messages) == 1                                         # the review request
            assert snapshot(db_factory) == before                                  # no click approved or released anything


def test_slack_signature_and_text_rules():
    body = b"payload=%7B%7D"
    verify(SLACK_SECRET, signed(body, at=1_000_000), body, at=1_000_100)
    with pytest.raises(SignatureError):
        verify(SLACK_SECRET, signed(body, at=1_000_000), body, at=1_000_301)
    with pytest.raises(SignatureError):
        verify(SLACK_SECRET, {"x-slack-request-timestamp": "abc", "x-slack-signature": "v0=00"}, body)
    assert slack_response_url("https://hooks.slack.com/actions/T/1/x")
    for url in ("http://hooks.slack.com/a", "https://hooks.slack.com.evil.example/a", "https://user@hooks.slack.com/a",
                "https://hooks.slack.com:8443/a", "not a url"):
        assert not slack_response_url(url)
    change = {"id": 3, "service": "Evil <!channel> & <https://x.example|click>", "version": 2, "previous_version": 1,
              "held": 2, "enforcement": "REVIEW_REQUIRED", "dimensions": []}
    text = json.dumps(blocks_for(change, workspace="sandbox", link="https://privora.example/#/sandbox/changes/3")["blocks"][1:])
    assert "<!channel>" not in text and "&lt;!channel&gt;" in text
    with pytest.raises(ValueError):
        IntegrationSettings(slack_webhook="http://hooks.slack.com/services/x").validate()


BOT = "-".join(["xoxb", "1234567890", "0987654321", "testtokennotreal00"])   # assembled so it never looks like a real token


async def test_slack_posts_as_the_bot_when_a_bot_token_is_set(stack):
    """LIVE_SLACK_BOT_TOKEN + LIVE_SLACK_CHANNEL: chat.postMessage as the app's bot, no incoming webhook needed."""
    build, policies, _ = stack
    calls = []

    def slack_api(request):
        calls.append(request)
        return httpx.Response(200, json={"ok": True, "channel": "C123", "ts": "1.2"})

    app = build(slack_bot_token=BOT, slack_channel="#privora-alerts", transport=httpx.MockTransport(slack_api))
    async with app.router.lifespan_context(app):
        change_id = await held_change(app, policies)
        hub = app.state.outbound
        hub.handle(event("policy.changed", change_id=change_id))
        await hub.settle()
    assert len(calls) == 1
    request = calls[0]
    assert str(request.url) == "https://slack.com/api/chat.postMessage"
    assert request.headers["authorization"] == f"Bearer {BOT}"
    body = json.loads(request.content)
    assert body["channel"] == "#privora-alerts" and any(block["type"] == "actions" for block in body["blocks"])


async def test_slack_bot_errors_are_reported_without_the_token(stack):
    build, policies, _ = stack

    def refuse(request):
        return httpx.Response(200, json={"ok": False, "error": "not_in_channel"})

    app = build(slack_bot_token=BOT, slack_channel="#privora-alerts", transport=httpx.MockTransport(refuse))
    async with app.router.lifespan_context(app):
        change_id = await held_change(app, policies)
        with pytest.raises(ConnectionError) as problem:
            await app.state.outbound.slack.post_change(change_id)
    assert "not_in_channel" in str(problem.value) and BOT not in str(problem.value)


@pytest.mark.parametrize("token,channel", [("xoxp-user-token-not-a-bot-000", "#alerts"), (BOT, "alerts"), (BOT, ""),
                                           ("", "#alerts"), ("xapp-1-A0-app-level-token-000000", "#alerts")])
def test_slack_bot_settings_are_checked(token, channel):
    with pytest.raises(ValueError, match="LIVE_SLACK_(BOT_TOKEN|CHANNEL)"):
        IntegrationSettings(slack_bot_token=token, slack_channel=channel).validate()
