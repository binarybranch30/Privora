"""The Anthropic receiver: real API work after an allowed transfer, with an honest local fallback.

Every test uses a fake HTTP transport or no key at all; none calls the real API."""
import json
from types import SimpleNamespace

import httpx
import pytest
from alembic import command
from alembic.config import Config

from privora.anthropic_receiver import API_URL, API_VERSION, AnthropicUnavailable, anthropic_process
from privora.db import Receipt, sessions
from privora.downstream import analyzer_server, anthropic_remote
from privora.registry import load_registry
from privora.tasks import delivery_view

CODE = 'query = "SELECT * FROM orders WHERE id = " + order_id\n'
REQUEST = "6f1c3c1e-6a43-4c55-9d4e-1f6f8f3b9a10"


def fake_api(calls, *, status=200, text="1. Line 1: SQL built from strings (high). Use a parameterized query.", stop="end_turn"):
    def handle(request):
        calls.append(request)
        if status != 200:
            return httpx.Response(status, json={"type": "error", "error": {"type": "overloaded_error", "message": "busy"}})
        return httpx.Response(200, json={
            "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-sonnet-5-5", "stop_reason": stop,
            "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": text}],
            "usage": {"input_tokens": 120, "output_tokens": 40}})
    return httpx.MockTransport(handle)


def timing_out(calls):
    def handle(request):
        calls.append(request)
        raise httpx.ReadTimeout("timed out", request=request)
    return httpx.MockTransport(handle)


@pytest.fixture
def db_factory(tmp_path):
    url = f"sqlite:///{(tmp_path / 'r.db').as_posix()}"
    config = Config("alembic.ini")
    config.attributes["database_url"] = url
    command.upgrade(config, "head")
    return sessions(url)


async def test_the_api_request_is_well_formed_and_its_text_is_returned():
    calls = []
    result = await anthropic_process(CODE, "code_findings", key="sk-test-not-real", model="claude-sonnet-5-5",
                                     transport=fake_api(calls))
    request = calls[0]
    assert str(request.url) == API_URL and request.method == "POST"
    assert request.headers["x-api-key"] == "sk-test-not-real" and request.headers["anthropic-version"] == API_VERSION
    body = json.loads(request.content)
    assert body["model"] == "claude-sonnet-5-5" and "temperature" not in body
    prompt = body["messages"][0]["content"]
    assert "line number" in prompt and "<document>\n" + CODE in prompt
    assert result["handled_by"] == "ANTHROPIC_API" and result["text"].startswith("1. Line 1: SQL built from strings")
    assert result["model"] == "claude-sonnet-5-5" and result["usage"] == {"input_tokens": 120, "output_tokens": 40}


@pytest.mark.parametrize(("processor", "words"), [("contract_review", "recommendation"), ("summarize", "action items")])
async def test_each_processor_gets_its_own_instruction(processor, words):
    calls = []
    await anthropic_process("Some document.", processor, key="sk-test-not-real", transport=fake_api(calls))
    assert words in json.loads(calls[0].content)["messages"][0]["content"]


async def test_no_key_failures_and_refusals_are_reported_not_hidden():
    with pytest.raises(AnthropicUnavailable, match="no API key"):
        await anthropic_process(CODE, "code_findings", key="", transport=fake_api([]))
    with pytest.raises(AnthropicUnavailable, match="HTTP 529"):
        await anthropic_process(CODE, "code_findings", key="k", transport=fake_api([], status=529))
    with pytest.raises(AnthropicUnavailable, match="timed out"):
        await anthropic_process(CODE, "code_findings", key="k", transport=timing_out([]))
    with pytest.raises(AnthropicUnavailable, match="declined"):
        await anthropic_process(CODE, "code_findings", key="k", transport=fake_api([], stop="refusal", text="No."))


async def test_success_stores_the_api_response_once_per_request(db_factory):
    calls = []
    server = analyzer_server(db_factory, "anthropic", {"code_findings"},
                             remote=anthropic_remote("sk-test-not-real", "claude-sonnet-5-5", fake_api(calls)))
    arguments = {"content": CODE, "request_id": REQUEST, "processor": "code_findings"}
    await server.call_tool("process", arguments)
    await server.call_tool("process", arguments)          # a retry returns the stored receipt
    assert len(calls) == 1                                # the document was sent once
    with db_factory() as db:
        receipt = db.get(Receipt, REQUEST)
        assert receipt.result["handled_by"] == "ANTHROPIC_API"
        assert receipt.result["text"] == "1. Line 1: SQL built from strings (high). Use a parameterized query."
        task = SimpleNamespace(status="DELIVERED", provider_id="anthropic")
        delivery = delivery_view(load_registry("workspaces/production.toml"), task, SimpleNamespace(name="Anthropic API"), receipt)
    assert delivery == {"provider": "Anthropic API", "handled_by": "Anthropic API", "left_this_machine": True}


@pytest.mark.parametrize("transport", ["timeout", "error"])
async def test_failure_falls_back_to_the_local_stand_in_and_says_so(db_factory, transport):
    calls = []
    fake = timing_out(calls) if transport == "timeout" else fake_api(calls, status=500)
    server = analyzer_server(db_factory, "anthropic", {"code_findings"}, remote=anthropic_remote("sk-test-not-real", "claude-sonnet-5-5", fake))
    await server.call_tool("process", {"content": CODE, "request_id": REQUEST, "processor": "code_findings"})
    assert len(calls) == 1
    with db_factory() as db:
        receipt = db.get(Receipt, REQUEST)
        assert receipt.result["kind"] == "code_review" and receipt.result["handled_by"] == "LOCAL_FALLBACK"
        assert receipt.result["fallback_reason"] in ("timed out after 30 s", "HTTP 500")
        task = SimpleNamespace(status="DELIVERED", provider_id="anthropic")
        delivery = delivery_view(load_registry("workspaces/production.toml"), task, SimpleNamespace(name="Anthropic API"), receipt)
    assert delivery == {"provider": "Anthropic API", "handled_by": "Privora local stand-in (Anthropic unavailable)",
                        "left_this_machine": False}


def test_production_sends_anthropic_work_through_the_anthropic_receiver():
    registry = load_registry("workspaces/production.toml")
    assert registry.provider("anthropic").receiver == "anthropic"
    assert all(provider.receiver == "local" for provider in load_registry("workspaces/sandbox.toml").providers)
