"""Shared set-up for the integration tests: a real workspace app (SQLite, real vault and receiver processes) with
documents that carry canary strings, so a test can prove no document text leaves through an integration."""
from contextlib import asynccontextmanager
from email import message_from_bytes, policy

import httpx
import pytest
from alembic import command
from alembic.config import Config

from privora import integrations
from privora.app import create_app
from privora.db import sessions
from privora.integrations.config import IntegrationSettings
from privora.live_config import LiveSettings
from test_workspace import ADMIN, MCP, SAFE, TOKENS, TRAINING, drain, registry_for  # noqa: F401 - re-exported

CANARIES = ("CANARY-SECRET-7f3a91", "CANARY-CODE-LINE-55e2", "CANARY-PUBLIC-NOTE-0c4d", "CANARY-TICKET-b81e")
DASHBOARD = "https://privora.example"


def write_canary_documents(vault):
    (vault / "secret.py").write_text(f'API_KEY = "{CANARIES[0]}"\nprint("{CANARIES[1]}")\n', encoding="utf-8")
    (vault / "public.md").write_text(f"Our public launch note mentions {CANARIES[2]} to everyone today. "
                                     "It is a long sentence about the launch so the summary keeps it.\n", encoding="utf-8")
    (vault / "ticket.txt").write_text(f"Subject: Checkout down {CANARIES[3]}\nThe site is down for all users, urgent.\n", encoding="utf-8")


@pytest.fixture
def stack(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'ws.db').as_posix()}"
    config = Config("alembic.ini")
    config.attributes["database_url"] = url
    command.upgrade(config, "head")
    policies = {"coder": SAFE, "helpdesk": SAFE}

    async def fetch(target, hosts, fixture_ca=""):
        return target, policies[target.split("/p/")[1].split("/")[0]]

    def build(*, auto_authorize=True, transport=None, **overrides):
        values = {"workspace": "sandbox", "dashboard_url": DASHBOARD, "logs_dir": str(tmp_path / "logs")} | overrides
        chosen = IntegrationSettings(**values)
        others = [ADMIN, MCP, *TOKENS.values()]
        monkeypatch.setattr(integrations, "load_settings", lambda _: chosen.validate(other_secrets=others))
        settings = LiveSettings(url, ADMIN, MCP, frozenset({"policy.example"}), workspace="sandbox", actor_tokens=TOKENS,
                                dashboard_url=DASHBOARD)
        registry = registry_for(tmp_path, auto_authorize=auto_authorize)
        write_canary_documents(tmp_path / "vault")
        app = create_app(settings, registry, fetch=fetch, schedule=False)
        if transport is not None:
            app.state.integrations.set_transport(transport)
        return app

    return build, policies, sessions(url)


@asynccontextmanager
async def signed_in(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost", timeout=60) as http:
        headers = {"X-Privora-Live": "1"}
        assert (await http.post("/api/session", json={"secret": ADMIN}, headers=headers)).status_code == 200
        http.headers.update(headers | {"Cookie": "privora_session=" + http.cookies.get("privora_session", path="/api/ws/sandbox")})
        http.cookies.clear()
        yield http


@asynccontextmanager
async def anonymous(app, headers=None):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost", headers=headers or {}, timeout=60) as http:
        yield http


async def held_change(app, policies):
    """Deliver work under safe terms, then change the terms so confidential work is held. Returns the change ID."""
    queue, refresh = app.state.queue, app.state.refresh
    await refresh("coder")
    await refresh("helpdesk")
    for key in ("c1", "c2"):
        queue.submit("ana", "ana-review", "secret-code", key)
    queue.submit("ana", "ana-public", "public-note", "p1")
    queue.submit("ben", "ben-triage", "ticket", "t1")
    await drain(queue)
    policies["coder"] = TRAINING
    change_id = (await refresh("coder"))["change_id"]
    queue.submit("ana", "ana-review", "secret-code", "c3")
    await drain(queue)
    return change_id


def event(kind, *, change_id=None, event_id="evt-1", workspace="sandbox", **data):
    if change_id is not None:
        data["change_id"] = change_id
    return {"id": event_id, "type": kind, "workspace": workspace, "at": "2026-12-01T10:00:00+00:00", "data": data, "link": None}


def all_text(raw):
    """Every decoded text part and attachment of one email, plus its headers."""
    message = message_from_bytes(raw, policy=policy.default)
    parts = [str(value) for value in message.values()]
    for part in message.walk():
        if part.is_multipart():
            continue
        payload = part.get_payload(decode=True) or b""
        parts.append(payload.decode("utf-8", "replace"))
    return "\n".join(parts)


def receipt_strings(db_factory):
    """Text the receiving services produced from the documents (summaries, findings): it must never be re-sent."""
    from sqlalchemy import select

    from privora.db import Receipt

    found = []

    def walk(value):
        if isinstance(value, str) and len(value) >= 16:
            found.append(value)
        elif isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    with db_factory() as db:
        for receipt in db.scalars(select(Receipt)):
            walk(receipt.result)
    return found
