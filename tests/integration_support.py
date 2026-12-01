"""Shared harness for the integration tests (events, tokens, notices): a real workspace app on SQLite,
real vault and receiver subprocesses, a fake policy fetcher that records every URL it is asked for, and a
recording webhook transport. Everything is synthetic."""
import json
from contextlib import asynccontextmanager

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from privora.app import create_app
from privora.db import sessions
from privora.live_config import LiveSettings
from privora.live_fetch import FetchError, permitted_url
from privora.models import Task
from privora.registry import Registry

SAFE = ("We do not use customer content to train our models. We retain customer content for 14 days. "
        "We share customer content only with service providers who process it on our behalf. "
        "No human reviews customer content except to investigate abuse.")
TRAINING = SAFE.replace("We do not use customer content to train our models.",
                        "We may use customer content to train and improve our models.")
ADMIN = "local-test-admin-secret-not-real"
MCP = "local-test-mcp-secret-not-real-x"
ACTOR_TOKENS = {"ana": "ana-token-for-tests-only-0001", "ben": "ben-token-for-tests-only-0002"}
CODER_URL = "https://coder.example/legal/privacy"
HELP_URL = "https://help.example/privacy"
SECRET_CODE = 'API_KEY = "abcdef123456-synthetic"\nprint("integration harness")\n'
TICKET = "Subject: Checkout down\nThe checkout page is down for every shopper in Lisbon, urgent.\n"
PUBLIC_NOTE = "Our public launch note says hello to everyone today.\n"
DOCUMENT_TEXTS = ("abcdef123456-synthetic", "integration harness", "every shopper in Lisbon", "launch note says hello")
HOOK_SECRET = "whsec-test-0123456789abcdef"
MUTATE = {"X-Privora-Live": "1"}


def registry_for(tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir(exist_ok=True)
    (vault / "secret.py").write_text(SECRET_CODE, encoding="utf-8")
    (vault / "public.md").write_text(PUBLIC_NOTE, encoding="utf-8")
    (vault / "ticket.txt").write_text(TICKET, encoding="utf-8")
    return Registry.model_validate({
        "workspace": {"id": "sandbox", "name": "Test Co", "environment": "sandbox", "auto_authorize": True,
                      "check_seconds": 2, "stale_seconds": 600},
        "rule": {"id": "test-rule", "version": 1, "confidential": {
            "training": ["PROHIBITED", "OPT_IN"], "retention_max_days": 30,
            "sharing": ["NONE", "SERVICE_PROVIDERS_ONLY"], "human_review": ["NONE", "ABUSE_ONLY"]}},
        "sources": [{"id": "vault", "name": "Vault", "kind": "vault", "root": str(vault)}],
        "providers": [
            {"id": "coder", "name": "Coder", "policy_url": CODER_URL, "processors": ["code_findings", "summarize"]},
            {"id": "helpdesk", "name": "Helpdesk", "policy_url": HELP_URL, "processors": ["ticket_classify"]},
        ],
        "actors": [{"id": "ana", "name": "Ana"}, {"id": "ben", "name": "Ben"}],
        "resources": [
            {"id": "secret-code", "source": "vault", "path": "secret.py", "classification": "CONFIDENTIAL", "title": "Payments code"},
            {"id": "public-note", "source": "vault", "path": "public.md", "classification": "PUBLIC"},
            {"id": "ticket", "source": "vault", "path": "ticket.txt", "classification": "CONFIDENTIAL"},
        ],
        "workflows": [
            {"id": "ana-review", "name": "Code review", "actor": "ana", "provider": "coder", "operation": "code_review",
             "processor": "code_findings", "resources": ["secret-code"]},
            {"id": "ana-public", "name": "Public summary", "actor": "ana", "provider": "coder", "operation": "summarize",
             "processor": "summarize", "resources": ["public-note"]},
            {"id": "ben-triage", "name": "Triage", "actor": "ben", "provider": "helpdesk", "operation": "ticket_triage",
             "processor": "ticket_classify", "resources": ["ticket"]},
        ],
    })


class Pages:
    """A fake fetcher. It enforces the host scope it is given, as the real one does, and records every URL."""

    def __init__(self):
        self.text = {CODER_URL: SAFE, HELP_URL: SAFE}
        self.final = {}          # url -> final url after "redirects"
        self.fetched = []

    async def __call__(self, target, allowed, fixture_ca=""):
        self.fetched.append(target)
        permitted_url(target, allowed)
        value = self.text.get(target)
        if value is None:
            raise FetchError("POLICY_UNAVAILABLE")
        if isinstance(value, Exception):
            raise value
        return self.final.get(target, target), value


class Hooks:
    """Records webhook requests; `respond` decides each answer (a status, an exception, or a coroutine)."""

    def __init__(self):
        self.requests = []
        self.respond = lambda request: 200

    async def handler(self, request):
        self.requests.append(request)
        outcome = self.respond(request)
        if hasattr(outcome, "__await__"):
            outcome = await outcome
        if isinstance(outcome, Exception):
            raise outcome
        return httpx.Response(outcome)

    def bodies(self, host=None, event=None):
        return [json.loads(r.content) for r in self.requests
                if (host is None or r.url.host == host) and (event is None or r.headers.get("x-privora-event") == event)]

    def events(self, host=None):
        return [r.headers.get("x-privora-event") for r in self.requests if host is None or r.url.host == host]


@pytest.fixture
def workspace(tmp_path):
    url = f"sqlite:///{(tmp_path / 'ws.db').as_posix()}"
    config = Config("alembic.ini")
    config.attributes["database_url"] = url
    command.upgrade(config, "head")
    pages, hooks = Pages(), Hooks()

    def build(**overrides):
        settings = LiveSettings(url, ADMIN, MCP, frozenset({"coder.example", "help.example"}), workspace="sandbox",
                                actor_tokens=ACTOR_TOKENS, dashboard_url="https://privora.example", **overrides)
        app = create_app(settings, registry_for(tmp_path), fetch=pages, schedule=False,
                         alert_transport=httpx.MockTransport(hooks.handler))
        hub = app.state.integrations.hub
        if hub is not None:
            hub.backoff = (0, 0)
        return app

    return build, pages, hooks, sessions(url)


@asynccontextmanager
async def running(app, login=True):
    async with app.router.lifespan_context(app), \
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as http:
        if login:
            response = await http.post("/api/session", json={"secret": ADMIN}, headers=MUTATE)
            assert response.status_code == 200
            # The session cookie is scoped to the dashboard proxy path; send it explicitly to the instance.
            cookie = http.cookies.get("privora_session", path="/api/ws/sandbox")
            http.cookies.clear()
            http.headers["Cookie"] = f"privora_session={cookie}"
        yield http


async def drain(app, limit=30):
    for _ in range(limit):
        if not await app.state.queue.process_next():
            break
    integrations = app.state.integrations
    await integrations.pump_once()
    if integrations.hub is not None:
        await integrations.hub.drain()


def statuses(db_factory):
    with db_factory() as db:
        return {task.client_task_id: (task.status, task.reason) for task in db.scalars(select(Task))}
