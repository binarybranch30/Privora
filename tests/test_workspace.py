"""End-to-end tests for the workspace pipeline: policy -> claims -> decision -> task -> receipt."""
from contextlib import asynccontextmanager

import httpx
import pytest
from alembic import command
from alembic.config import Config
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import select

from privora.app import create_app
from privora.db import Change, Receipt, Service, sessions
from privora.live_config import LiveSettings
from privora.models import Task, TaskEvent
from privora.registry import Registry, sync_registry

SAFE = ("We do not use customer content to train our models. We retain customer content for 14 days. "
        "We share customer content only with service providers who process it on our behalf. "
        "No human reviews customer content except to investigate abuse.")
TRAINING = SAFE.replace("We do not use customer content to train our models.",
                        "We may use customer content to train and improve our models.")
REWORDED = SAFE.replace("We retain customer content for 14 days.", "Customer content is kept for 14 days and then deleted.")
AMBIGUOUS = SAFE + " Some content may be retained for an extended period."
ADMIN = "local-test-admin-secret-not-real"
MCP = "local-test-mcp-secret-not-real-x"
TOKENS = {"ana": "ana-token-for-tests-only-0001", "ben": "ben-token-for-tests-only-0002"}


def registry_for(tmp_path, *, auto_authorize=True):
    vault = tmp_path / "vault"
    vault.mkdir(exist_ok=True)
    (vault / "secret.py").write_text('API_KEY = "abcdef123456"\nprint("hi")\n', encoding="utf-8")
    (vault / "public.md").write_text("Our public launch note says hello to everyone today.\n", encoding="utf-8")
    (vault / "ticket.txt").write_text("Subject: Checkout down\nThe site is down for all users, urgent.\n", encoding="utf-8")
    registry = Registry.model_validate({
        "workspace": {"id": "sandbox", "name": "Test Co", "environment": "sandbox", "auto_authorize": auto_authorize,
                      "check_seconds": 2, "stale_seconds": 600},
        "rule": {"id": "test-rule", "version": 1, "confidential": {
            "training": ["PROHIBITED", "OPT_IN"], "retention_max_days": 30,
            "sharing": ["NONE", "SERVICE_PROVIDERS_ONLY"], "human_review": ["NONE", "ABUSE_ONLY"]}},
        "sources": [{"id": "vault", "name": "Vault", "kind": "vault", "root": str(vault)}],
        "providers": [
            {"id": "coder", "name": "Coder", "policy_url": "https://policy.example/p/coder/privacy", "processors": ["code_findings", "summarize"]},
            {"id": "helpdesk", "name": "Helpdesk", "policy_url": "https://policy.example/p/helpdesk/privacy", "processors": ["ticket_classify"]},
        ],
        "actors": [{"id": "ana", "name": "Ana"}, {"id": "ben", "name": "Ben"}],
        "resources": [
            {"id": "secret-code", "source": "vault", "path": "secret.py", "classification": "CONFIDENTIAL"},
            {"id": "public-note", "source": "vault", "path": "public.md", "classification": "PUBLIC"},
            {"id": "ticket", "source": "vault", "path": "ticket.txt", "classification": "CONFIDENTIAL"},
        ],
        "workflows": [
            {"id": "ana-review", "name": "Review", "actor": "ana", "provider": "coder", "operation": "code_review",
             "processor": "code_findings", "resources": ["secret-code"]},
            {"id": "ana-public", "name": "Public summary", "actor": "ana", "provider": "coder", "operation": "summarize",
             "processor": "summarize", "resources": ["public-note"]},
            {"id": "ben-triage", "name": "Triage", "actor": "ben", "provider": "helpdesk", "operation": "ticket_triage",
             "processor": "ticket_classify", "resources": ["ticket"]},
        ],
    })
    return registry


@pytest.fixture
def harness(tmp_path):
    url = f"sqlite:///{(tmp_path / 'ws.db').as_posix()}"
    config = Config("alembic.ini")
    config.attributes["database_url"] = url
    command.upgrade(config, "head")
    policies = {"coder": SAFE, "helpdesk": SAFE}

    async def fetch(target, hosts, fixture_ca=""):
        name = target.split("/p/")[1].split("/")[0]
        if isinstance(policies[name], Exception):
            raise policies[name]
        return target, policies[name]

    def build(auto_authorize=True, environment="sandbox", settings_overrides=None, registry_edit=None, alert_transport=None):
        settings = LiveSettings(url, ADMIN, MCP, frozenset({"policy.example"}), workspace="sandbox", actor_tokens=TOKENS,
                                **(settings_overrides or {}))
        registry = registry_for(tmp_path, auto_authorize=auto_authorize)
        registry.workspace.environment = environment
        if registry_edit:
            registry_edit(registry)
        app = create_app(settings, registry, fetch=fetch, schedule=False, alert_transport=alert_transport)
        return app

    return build, policies, sessions(url)


async def drain(queue, limit=20):
    for _ in range(limit):
        if not await queue.process_next():
            return


def statuses(db_factory):
    with db_factory() as db:
        return {task.client_task_id: (task.status, task.reason) for task in db.scalars(select(Task))}


async def test_hold_resume_and_selective_enforcement(harness):
    build, policies, db_factory = harness
    app = build()
    queue, refresh = app.state.queue, app.state.refresh
    async with app.router.lifespan_context(app):
        assert (await refresh("coder"))["status"] == "OK"
        await refresh("helpdesk")
        with db_factory() as db:
            assert db.get(Service, "coder").approval_origin == "AUTO"

        queue.submit("ana", "ana-review", "secret-code", "c1")
        queue.submit("ana", "ana-public", "public-note", "p1")
        queue.submit("ben", "ben-triage", "ticket", "t1")
        await drain(queue)
        assert {key: value[0] for key, value in statuses(db_factory).items()} == {"c1": "DELIVERED", "p1": "DELIVERED", "t1": "DELIVERED"}
        with db_factory() as db:
            receipt = db.get(Receipt, db.scalar(select(Task.id).where(Task.client_task_id == "c1")))
            assert receipt.result["summary"]["high"] >= 1 and receipt.receiver == "coder"

        policies["coder"] = TRAINING
        observed = await refresh("coder")
        assert observed["changed"]
        with db_factory() as db:
            change = db.get(Change, observed["change_id"])
            assert change.relevance == "RELEVANT" and change.enforcement == "REVIEW_REQUIRED"
            assert [item["dimension"] for item in change.clauses] == ["training"]

        queue.submit("ana", "ana-review", "secret-code", "c2")
        queue.submit("ana", "ana-public", "public-note", "p2")
        queue.submit("ben", "ben-triage", "ticket", "t2")
        await drain(queue)
        state = statuses(db_factory)
        assert state["c2"] == ("WAITING_POLICY", "TRAINING_ALLOWED")
        assert state["p2"][0] == "DELIVERED"          # public work to the same provider continues
        assert state["t2"][0] == "DELIVERED"          # other providers continue
        with db_factory() as db:
            held = db.scalar(select(Task).where(Task.client_task_id == "c2"))
            assert held.policy_change_id == observed["change_id"] and db.get(Receipt, held.id) is None
            trace = db.scalar(select(TaskEvent.trace).where(TaskEvent.task_id == held.id, TaskEvent.status == "WAITING_POLICY"))
            training = next(step for step in trace if step["check"] == "training")
            assert training["result"] == "FAIL" and "train" in training["quotes"][0]

        policies["coder"] = REWORDED                   # same meaning as the approved version, different words
        reverted = await refresh("coder")
        with db_factory() as db:
            change = db.get(Change, reverted["change_id"])
            assert change.carried_forward and db.get(Service, "coder").status == "APPROVED"
        await drain(queue)
        assert statuses(db_factory)["c2"][0] == "DELIVERED"
        with db_factory() as db:
            held = db.scalar(select(Task).where(Task.client_task_id == "c2"))
            kinds = [e.status for e in db.scalars(select(TaskEvent).where(TaskEvent.task_id == held.id).order_by(TaskEvent.id))]
            assert kinds == ["QUEUED", "WAITING_POLICY", "RESUMED", "ADMITTED", "DELIVERED"]


async def test_ambiguous_wording_holds_confidential_work(harness):
    build, policies, db_factory = harness
    app = build()
    queue, refresh = app.state.queue, app.state.refresh
    async with app.router.lifespan_context(app):
        await refresh("coder")
        policies["coder"] = AMBIGUOUS
        observed = await refresh("coder")
        with db_factory() as db:
            assert db.get(Change, observed["change_id"]).relevance == "AMBIGUOUS"
        queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(queue)
        assert statuses(db_factory)["c1"] == ("WAITING_POLICY", "AMBIGUOUS_RETENTION")


async def test_reviewer_can_attest_and_release(harness):
    build, policies, db_factory = harness
    policies["coder"] = TRAINING
    app = build(auto_authorize=False)
    queue, refresh = app.state.queue, app.state.refresh
    async with app.router.lifespan_context(app):
        await refresh("coder")
        queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(queue)
        assert statuses(db_factory)["c1"] == ("WAITING_POLICY", "TRAINING_ALLOWED")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as http:
            headers = {"X-Privora-Live": "1"}
            assert (await http.post("/api/session", json={"secret": ADMIN}, headers=headers)).status_code == 200
            cookie = {"Cookie": "privora_session=" + http.cookies.get("privora_session", path="/api/ws/sandbox")}
            review = await http.post("/api/services/coder/review", headers=headers | cookie,
                                     json={"version": 1, "evidence": "Enterprise agreement section 4 excludes our data from training."})
            assert review.status_code == 200
            await drain(queue)
            assert statuses(db_factory)["c1"][0] == "DELIVERED"
            detail = (await http.get("/api/tasks", headers=cookie)).json()[0]
            assert detail["reason"] == "ADMIN_ATTESTED"


async def test_submission_rules_and_recovery(harness):
    build, _, db_factory = harness
    app = build()
    queue, refresh = app.state.queue, app.state.refresh
    async with app.router.lifespan_context(app):
        await refresh("coder")
        first = queue.submit("ana", "ana-review", "secret-code", "same-id")
        assert queue.submit("ana", "ana-review", "secret-code", "same-id")["id"] == first["id"]
        with pytest.raises(ValueError, match="different request"):
            queue.submit("ana", "ana-public", "public-note", "same-id")
        with pytest.raises(ValueError, match="not available"):
            queue.submit("ben", "ana-review", "secret-code", "x")
        with pytest.raises(ValueError, match="not registered"):
            queue.submit("ana", "ana-review", "public-note", "y")
        with db_factory.begin() as db:
            db.get(Task, first["id"]).status = "RUNNING"
        queue.recover()
        assert statuses(db_factory)["same-id"] == ("INTERRUPTED", "DELIVERY_OUTCOME_UNKNOWN")


async def test_agents_can_check_a_transfer_without_sending_it(harness):
    build, _, db_factory = harness
    app = build(auto_authorize=False)
    async with app.router.lifespan_context(app), admin_client(app) as http:
        await app.state.refresh("coder")

        async def check(token, workflow, resource):
            return await mcp_call(app, token, "check_transfer", {"workflow_id": workflow, "resource_id": resource})

        held = (await check(TOKENS["ana"], "ana-review", "secret-code")).structuredContent
        assert (held["decision"], held["outcome"], held["provider"]["id"]) == ("REVIEW_REQUIRED", "WOULD_WAIT", "coder")
        assert held["resource"]["classification"] == "CONFIDENTIAL" and held["trace"] and held["policy_version"] == 1
        assert (await check(TOKENS["ana"], "ana-public", "public-note")).structuredContent["outcome"] == "WOULD_SEND"
        with db_factory() as db:
            assert db.scalars(select(Task)).first() is None            # a dry run creates no task

        evidence = {"version": 1, "evidence": "Enterprise agreement section 4 excludes our data from training."}
        assert (await http.post("/api/services/coder/review", json=evidence)).status_code == 200
        assert (await check(TOKENS["ana"], "ana-review", "secret-code")).structuredContent["outcome"] == "WOULD_SEND"

        # The same registration checks as submit_task, with a next step for the agent.
        other = await check(TOKENS["ben"], "ana-review", "secret-code")
        assert other.isError and "list_my_workflows" in other.content[0].text
        unregistered = await check(TOKENS["ana"], "ana-review", "public-note")
        assert unregistered.isError and "resources each workflow accepts" in unregistered.content[0].text
        reused = await mcp_call(app, TOKENS["ana"], "submit_task", {"workflow_id": "ana-review", "resource_id": "secret-code", "client_task_id": "k"})
        assert not reused.isError
        clash = await mcp_call(app, TOKENS["ana"], "submit_task", {"workflow_id": "ana-public", "resource_id": "public-note", "client_task_id": "k"})
        assert clash.isError and "new client_task_id" in clash.content[0].text


async def test_mcp_tools_declare_what_they_do(harness):
    app = harness[0]()
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), headers={"Authorization": "Bearer " + TOKENS["ana"]}, timeout=30) as client:
            async with streamable_http_client("http://127.0.0.1:8002/mcp/", http_client=client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = {tool.name: tool for tool in (await session.list_tools()).tools}
    reading = {"list_my_workflows", "check_transfer", "get_task_status", "list_my_tasks", "get_workload_session"}
    assert set(tools) == reading | {"submit_task"}
    assert all(tool.title for tool in tools.values())
    for name in reading:
        assert tools[name].annotations.readOnlyHint is True and tools[name].annotations.openWorldHint is False, name
    submit = tools["submit_task"].annotations
    assert (submit.readOnlyHint, submit.destructiveHint, submit.idempotentHint, submit.openWorldHint) == (False, False, True, True)


async def test_mcp_tools_identify_the_actor(harness):
    build, _, db_factory = harness
    app = build()
    async with app.router.lifespan_context(app):
        await app.state.refresh("coder")
        transport = httpx.ASGITransport(app=app)

        async def call(token, name, arguments):
            async with httpx.AsyncClient(transport=transport, headers={"Authorization": "Bearer " + token}, timeout=30) as client:
                async with streamable_http_client("http://127.0.0.1:8002/mcp/", http_client=client) as (read, write, _):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        return await session.call_tool(name, arguments)

        listed = await call(TOKENS["ana"], "list_my_workflows", {})
        assert {item["id"] for item in listed.structuredContent["workflows"]} == {"ana-review", "ana-public"}
        submitted = await call(TOKENS["ana"], "submit_task", {"workflow_id": "ana-review", "resource_id": "secret-code", "client_task_id": "m1"})
        task_id = submitted.structuredContent["id"]
        assert submitted.structuredContent["status"] == "QUEUED"
        assert (await call(TOKENS["ben"], "get_task_status", {"task_id": task_id})).isError
        assert (await call(TOKENS["ben"], "submit_task", {"workflow_id": "ana-review", "resource_id": "secret-code", "client_task_id": "m2"})).isError
        async with httpx.AsyncClient(transport=transport) as client:
            assert (await client.post("http://localhost/mcp/", json={})).status_code == 401
            assert (await client.post("http://localhost/mcp/", json={}, headers={"Authorization": "Bearer wrong"})).status_code == 401


def test_registry_sync_is_idempotent_and_rules_are_immutable(tmp_path):
    url = f"sqlite:///{(tmp_path / 'r.db').as_posix()}"
    config = Config("alembic.ini")
    config.attributes["database_url"] = url
    command.upgrade(config, "head")
    db_factory = sessions(url)
    registry = registry_for(tmp_path)
    for _ in range(2):
        with db_factory.begin() as db:
            sync_registry(db, registry, actor_tokens=TOKENS)
    changed = registry.model_copy(deep=True)
    changed.rule.confidential.retention_max_days = 90
    with pytest.raises(ValueError, match="cannot change"), db_factory.begin() as db:
        sync_registry(db, changed)


def test_workspace_database_must_match(monkeypatch, tmp_path):
    config = tmp_path / "ws.env"
    monkeypatch.setenv("PRIVORA_LIVE_CONFIG", str(config))
    base = f"LIVE_ADMIN_SECRET={ADMIN}\nLIVE_MCP_SECRET={MCP}\nLIVE_WORKSPACE=sandbox\n"
    config.write_text(base + "LIVE_DATABASE_URL=postgresql+psycopg://privora_live:x@localhost/privora_live\n")
    with pytest.raises(ValueError, match="privora_sandbox"):
        LiveSettings.load()
    config.write_text(base + "LIVE_DATABASE_URL=postgresql+psycopg://privora_sandbox:x@localhost/privora_sandbox\n")
    assert LiveSettings.load().workspace == "sandbox"


async def test_admin_adds_and_removes_providers_in_production(harness, tmp_path):
    build, policies, db_factory = harness
    sandbox = build()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=sandbox), base_url="http://localhost") as http:
        headers = {"X-Privora-Live": "1"}
        await http.post("/api/session", json={"secret": ADMIN}, headers=headers)
        cookie = {"Cookie": "privora_session=" + http.cookies.get("privora_session", path="/api/ws/sandbox")}
        refused = await http.post("/api/providers", headers=headers | cookie, json={"address": "https://acme.example/terms"})
        assert refused.status_code == 403

    seen = []

    async def fetch(target, hosts, fixture_ca=""):
        seen.append((target, hosts))
        if "acme.example" in target:
            return target, "Acme will not use Customer Content to train its models. We retain prompts for 30 days."
        name = target.split("/p/")[1].split("/")[0]
        return target, policies[name]

    registry = registry_for(tmp_path)
    registry.workspace.environment = "production"
    settings = LiveSettings(f"sqlite:///{(tmp_path / 'ws.db').as_posix()}", ADMIN, MCP, frozenset({"policy.example"}),
                            workspace="sandbox", actor_tokens=TOKENS)
    app = create_app(settings, registry, fetch=fetch, schedule=False)
    async with app.router.lifespan_context(app), \
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as http:
        headers = {"X-Privora-Live": "1"}
        await http.post("/api/session", json={"secret": ADMIN}, headers=headers)
        auth = headers | {"Cookie": "privora_session=" + http.cookies.get("privora_session", path="/api/ws/sandbox")}
        for bad in ("http://acme.example/terms", "https://10.0.0.1/terms", "https://localhost/terms", "https://acme.example:8443/x"):
            assert (await http.post("/api/providers", headers=auth, json={"address": bad})).status_code == 422, bad

        added = await http.post("/api/providers", headers=auth, json={"name": "Acme AI", "address": "https://acme.example/terms"})
        assert added.status_code == 200 and added.json()["id"] == "acme-ai" and added.json()["status"] == "OK"
        target, allowed = seen[-1]
        assert target == "https://acme.example/terms" and "docs.acme.example" in allowed  # its own company domain
        assert "policy.example" not in allowed and "evil.example" not in allowed
        listed = {item["id"]: item for item in (await http.get("/api/services", headers=auth)).json()}
        assert listed["acme-ai"]["added"] is True and listed["acme-ai"]["current_version"] == 1
        assert {d["dimension"]: d["value"] for d in listed["acme-ai"]["dimensions"]}["training"] == "PROHIBITED"
        assert (await http.post("/api/providers", headers=auth, json={"name": "Again", "address": "https://acme.example/terms"})).status_code == 409

        assert (await http.delete("/api/providers/coder", headers=auth)).status_code == 409
        assert (await http.delete("/api/providers/acme-ai", headers=auth)).status_code == 200
        assert "acme-ai" not in {item["id"] for item in (await http.get("/api/services", headers=auth)).json()}
        assert (await http.post("/api/services/acme-ai/refresh", headers=auth)).status_code == 404

        again = await http.post("/api/providers", headers=auth, json={"name": "Acme", "address": "https://acme.example/terms"})
        assert again.json()["id"] == "acme-ai" and again.json()["version"] == 1  # history resumed, not restarted
        with db_factory() as db:
            assert db.get(Service, "acme-ai").enabled


async def test_homepage_discovery_tracks_only_when_sure(harness, tmp_path):
    from privora.discovery import Candidate, Discovery

    _, _, db_factory = harness

    async def fetch(target, hosts, fixture_ca=""):
        return target, "Acme will not use Customer Content to train its models."

    def found(confident):
        chosen = Candidate(url="https://acme.example/legal/dpa", text="Data Processing Addendum", kind="data processing terms",
                           dimensions={"training": "RESOLVED"}, status="OK")
        return Discovery(entered="acme.example", site="acme.example", name="Acme", chosen=chosen if confident else None,
                         candidates=[chosen], pages_read=7, confident=confident)

    answers = {"acme.example": found(True), "unsure.example": found(False)}

    async def discover(address):
        return answers[address]

    registry = registry_for(tmp_path)
    registry.workspace.environment = "production"
    settings = LiveSettings(f"sqlite:///{(tmp_path / 'ws.db').as_posix()}", ADMIN, MCP, frozenset({"policy.example"}),
                            workspace="sandbox", actor_tokens=TOKENS)
    app = create_app(settings, registry, fetch=fetch, schedule=False, discover=discover)
    async with app.router.lifespan_context(app), \
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as http:
        headers = {"X-Privora-Live": "1"}
        await http.post("/api/session", json={"secret": ADMIN}, headers=headers)
        auth = headers | {"Cookie": "privora_session=" + http.cookies.get("privora_session", path="/api/ws/sandbox")}

        unsure = (await http.post("/api/providers", headers=auth, json={"address": "unsure.example"})).json()
        assert unsure["status"] == "NEEDS_CHOICE" and unsure["discovery"]["candidates"]
        with db_factory() as db:
            assert db.get(Service, "acme") is None  # nothing is tracked until the person chooses

        sure = (await http.post("/api/providers", headers=auth, json={"address": "acme.example"})).json()
        assert sure["status"] == "OK" and sure["policy_url"] == "https://acme.example/legal/dpa" and sure["name"] == "Acme"
        assert sure["discovery"]["confident"] is True

        picked = (await http.post("/api/providers", headers=auth,
                                  json={"address": "https://unsure.example/privacy", "exact": True})).json()
        assert picked["status"] == "OK" and picked["name"] == "Unsure"


async def test_unreadable_terms_keep_the_last_decision_for_the_grace_period(harness):
    from datetime import timedelta

    from privora.db import now
    from privora.live_fetch import FetchError

    build, policies, db_factory = harness
    app = build()
    queue, refresh = app.state.queue, app.state.refresh
    async with app.router.lifespan_context(app):
        policies["helpdesk"] = TRAINING
        await refresh("coder")
        await refresh("helpdesk")
        queue.submit("ben", "ben-triage", "ticket", "held-before")
        await drain(queue)
        assert statuses(db_factory)["held-before"] == ("WAITING_POLICY", "TRAINING_ALLOWED")

        # Both sites go down. Within the grace period the last version read keeps deciding.
        policies["coder"] = policies["helpdesk"] = FetchError("POLICY_UNAVAILABLE")
        assert (await refresh("coder"))["status"] == "POLICY_UNAVAILABLE"
        await refresh("helpdesk")
        queue.submit("ana", "ana-review", "secret-code", "during-outage")
        await drain(queue)
        assert statuses(db_factory)["during-outage"][0] == "DELIVERED"
        assert statuses(db_factory)["held-before"] == ("WAITING_POLICY", "TRAINING_ALLOWED")
        with db_factory() as db:
            task = db.scalar(select(Task).where(Task.client_task_id == "during-outage"))
            trace = [e for e in db.scalars(select(TaskEvent).where(TaskEvent.task_id == task.id)) if e.trace][-1].trace
            assert "latest read failed" in next(step for step in trace if step["check"] == "monitoring")["observed"]

        # Past the grace period (stale_seconds = 600), confidential work waits; public work never does.
        with db_factory.begin() as db:
            db.get(Service, "coder").last_checked = now() - timedelta(seconds=601)
        queue.submit("ana", "ana-review", "secret-code", "after-grace")
        queue.submit("ana", "ana-public", "public-note", "public-after-grace")
        await drain(queue)
        assert statuses(db_factory)["after-grace"] == ("WAITING_POLICY", "POLICY_UNAVAILABLE")
        assert statuses(db_factory)["public-after-grace"][0] == "DELIVERED"

        # The site comes back: the held work resumes on its own.
        policies["coder"] = SAFE
        await refresh("coder")
        await drain(queue)
        assert statuses(db_factory)["after-grace"][0] == "DELIVERED"


def test_sandbox_can_read_the_public_policy_site(monkeypatch):
    from privora.registry import load_registry

    monkeypatch.delenv("PRIVORA_POLICY_SITE", raising=False)
    local = load_registry("workspaces/sandbox.toml")
    assert all(p.fixture and p.policy_url.startswith("https://127.0.0.1:8450/p/") for p in local.providers)

    monkeypatch.setenv("PRIVORA_POLICY_SITE", "https://policy.example.org/")
    public = load_registry("workspaces/sandbox.toml")
    assert all(not p.fixture and p.policy_url.startswith("https://policy.example.org/p/") for p in public.providers)
    assert load_registry("workspaces/production.toml").provider("anthropic").policy_url.startswith("https://www.anthropic.com/")

    for bad in ("http://policy.example.org", "https://127.0.0.1:8450", "https://policy.example.org/sub", "https://localhost"):
        monkeypatch.setenv("PRIVORA_POLICY_SITE", bad)
        with pytest.raises(ValueError):
            load_registry("workspaces/sandbox.toml")


@asynccontextmanager
async def admin_client(app):
    """A dashboard client signed in to the test workspace, with the mutation header set."""
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as http:
        headers = {"X-Privora-Live": "1"}
        assert (await http.post("/api/session", json={"secret": ADMIN}, headers=headers)).status_code == 200
        http.headers.update(headers | {"Cookie": "privora_session=" + http.cookies.get("privora_session", path="/api/ws/sandbox")})
        http.cookies.clear()
        yield http


async def mcp_call(app, token, name, arguments):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), headers={"Authorization": "Bearer " + token}, timeout=30) as client:
        async with streamable_http_client("http://127.0.0.1:8002/mcp/", http_client=client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await session.call_tool(name, arguments)


async def test_delivery_reports_who_actually_processed_the_document(harness):
    build, policies, db_factory = harness
    app = build(auto_authorize=False, environment="production")
    queue, refresh = app.state.queue, app.state.refresh
    async with app.router.lifespan_context(app):
        await refresh("coder")
        delivered = queue.submit("ana", "ana-public", "public-note", "p1")
        held = queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(queue)
        local = {"provider": "Coder", "handled_by": "Privora local stand-in", "left_this_machine": False}

        status = await mcp_call(app, TOKENS["ana"], "get_task_status", {"task_id": delivered["id"]})
        assert status.structuredContent["status"] == "DELIVERED" and status.structuredContent["delivery"] == local
        waiting = await mcp_call(app, TOKENS["ana"], "get_task_status", {"task_id": held["id"]})
        assert waiting.structuredContent["status"] == "WAITING_POLICY" and waiting.structuredContent["delivery"] is None
        listed = await mcp_call(app, TOKENS["ana"], "list_my_tasks", {})
        assert {item["id"]: item["delivery"] for item in listed.structuredContent["tasks"]} == {delivered["id"]: local, held["id"]: None}

        tools = await mcp_tool_descriptions(app)
        assert "delivery.handled_by" in tools["get_task_status"]

        async with admin_client(app) as http:
            assert (await http.get(f"/api/tasks/{delivered['id']}")).json()["delivery"] == local
            assert [item["delivery"] for item in (await http.get("/api/tasks?status=DELIVERED")).json()] == [local]


async def test_sandbox_delivery_names_the_fictional_service(harness):
    build, _, db_factory = harness
    app = build()
    queue = app.state.queue
    async with app.router.lifespan_context(app):
        await app.state.refresh("coder")
        task = queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(queue)
        with db_factory() as db:
            from privora.tasks import task_view
            view = task_view(db, db.get(Task, task["id"]), app.state.queue.registry)
        assert view["delivery"] == {"provider": "Coder", "handled_by": "fictional service (local)", "left_this_machine": False}


async def mcp_tool_descriptions(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), headers={"Authorization": "Bearer " + TOKENS["ana"]}, timeout=30) as client:
        async with streamable_http_client("http://127.0.0.1:8002/mcp/", http_client=client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return {tool.name: tool.description or "" for tool in (await session.list_tools()).tools}


async def test_reviewer_can_withdraw_an_approval(harness):
    build, policies, db_factory = harness
    app = build(auto_authorize=False)
    queue, refresh = app.state.queue, app.state.refresh
    async with app.router.lifespan_context(app), admin_client(app) as http:
        await refresh("coder")
        await refresh("helpdesk")
        evidence = {"version": 1, "evidence": "Enterprise agreement section 4 excludes our data from training."}
        reason = {"reason": "Legal asked us to pause confidential work until the new DPA is signed."}

        # Nothing approved yet: there is nothing to withdraw.
        assert (await http.post("/api/services/coder/revoke", json=reason)).status_code == 409
        assert (await http.post("/api/services/nobody/revoke", json=reason)).status_code == 404
        assert (await http.post("/api/services/coder/revoke", json={"reason": "   too short  "})).status_code == 422

        assert (await http.post("/api/services/coder/review", json=evidence)).status_code == 200
        assert (await http.post("/api/services/helpdesk/review", json=evidence)).status_code == 200
        queue.submit("ana", "ana-review", "secret-code", "before")
        await drain(queue)
        assert statuses(db_factory)["before"][0] == "DELIVERED"

        # The session alone is not enough to mutate, and no session at all is refused.
        assert (await http.post("/api/services/coder/revoke", json=reason, headers={"X-Privora-Live": ""})).status_code == 403
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as anonymous:
            assert (await anonymous.post("/api/services/coder/revoke", json=reason, headers={"X-Privora-Live": "1"})).status_code == 401

        revoked = await http.post("/api/services/coder/revoke", json=reason)
        assert revoked.status_code == 200 and revoked.json() == {"status": "REVOKED", "version": 1}
        assert (await http.post("/api/services/coder/revoke", json=reason)).status_code == 409   # already withdrawn
        with db_factory() as db:
            coder, helpdesk = db.get(Service, "coder"), db.get(Service, "helpdesk")
            assert (coder.status, coder.approved_version, coder.reason) == ("REVIEW_REQUIRED", None, "APPROVAL_REVOKED")
            assert (helpdesk.status, helpdesk.approved_version) == ("APPROVED", 1)    # other providers untouched
        detail = (await http.get("/api/services/coder")).json()
        assert [(item["action"], item["version"]) for item in detail["reviews"]] == [("REVOKED", 1), ("APPROVED", 1)]
        assert detail["reviews"][0]["text"] == reason["reason"]

        queue.submit("ana", "ana-review", "secret-code", "after")
        queue.submit("ana", "ana-public", "public-note", "public-after")
        queue.submit("ben", "ben-triage", "ticket", "other-provider")
        await drain(queue)
        state = statuses(db_factory)
        assert state["after"][0] == "WAITING_POLICY"
        assert state["public-after"][0] == "DELIVERED"       # public work keeps flowing
        assert state["other-provider"][0] == "DELIVERED"     # confidential work elsewhere keeps flowing

        # Re-reading the same terms does not bring the approval back.
        await refresh("coder")
        await drain(queue)
        assert statuses(db_factory)["after"][0] == "WAITING_POLICY"

        assert (await http.post("/api/services/coder/review", json=evidence)).status_code == 200
        await drain(queue)
        assert statuses(db_factory)["after"][0] == "DELIVERED"


async def test_withdrawn_approval_is_not_restored_automatically(harness):
    build, policies, db_factory = harness
    app = build()                                       # Sandbox: terms that meet the rule are approved automatically
    queue, refresh = app.state.queue, app.state.refresh
    async with app.router.lifespan_context(app), admin_client(app) as http:
        await refresh("coder")
        await refresh("helpdesk")
        reason = {"reason": "Pausing CodePilot while we check its new subprocessor list."}
        assert (await http.post("/api/services/coder/revoke", json=reason)).status_code == 200

        policies["coder"] = REWORDED                    # same meaning, new words: no carry-forward, no auto-approval
        observed = await refresh("coder")
        assert observed["changed"]
        with db_factory() as db:
            assert (db.get(Service, "coder").status, db.get(Service, "coder").reason) == ("REVIEW_REQUIRED", "APPROVAL_REVOKED")
            assert db.get(Service, "helpdesk").approval_origin == "AUTO"
        queue.submit("ana", "ana-review", "secret-code", "c1")
        queue.submit("ben", "ben-triage", "ticket", "t1")
        await drain(queue)
        assert statuses(db_factory)["c1"][0] == "WAITING_POLICY" and statuses(db_factory)["t1"][0] == "DELIVERED"

        approved = await http.post("/api/services/coder/review",
                                   json={"version": 2, "evidence": "Checked the subprocessor list; nothing changed."})
        assert approved.status_code == 200
        await drain(queue)
        assert statuses(db_factory)["c1"][0] == "DELIVERED"

        policies["coder"] = SAFE                        # after the new approval, the same meaning carries forward again
        assert (await refresh("coder"))["changed"]
        with db_factory() as db:
            assert db.get(Service, "coder").status == "APPROVED"


async def test_audit_export_for_auditors(harness, monkeypatch):
    import csv
    import io
    import json

    from privora import app as app_module

    build, policies, db_factory = harness
    policies["coder"] = TRAINING
    app = build(auto_authorize=False, environment="production")
    queue, refresh = app.state.queue, app.state.refresh
    async with app.router.lifespan_context(app):
        await refresh("coder")
        held = queue.submit("ana", "ana-review", "secret-code", "held")
        delivered = queue.submit("ana", "ana-public", "public-note", "delivered")
        await drain(queue)
        with db_factory.begin() as db:                  # a title a spreadsheet would otherwise run as a formula
            from privora.live_models import LiveResource
            db.get(LiveResource, "public-note").title = '=HYPERLINK("http://evil.example","Note, été")'

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as anonymous:
            assert (await anonymous.get("/api/audit/export?format=csv")).status_code == 401
            assert (await anonymous.get("/api/audit/export?format=json")).status_code == 401

        async with admin_client(app) as http:
            assert (await http.get("/api/audit/export?format=xml")).status_code == 422

            response = await http.get("/api/audit/export?format=csv")
            assert response.status_code == 200 and response.headers["content-type"].startswith("text/csv")
            disposition = response.headers["content-disposition"]
            assert disposition.startswith('attachment; filename="privora-sandbox-audit-') and disposition.endswith('.csv"')
            raw = response.content
            assert raw.startswith(b"\xef\xbb\xbf") and b"\r\n" in raw     # UTF-8 with BOM, Excel line endings
            rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
            assert list(rows[0]) == app_module.AUDIT_COLUMNS
            by_id = {row["task_id"]: row for row in rows}
            assert by_id[held["id"]]["status"] == "WAITING_POLICY" and by_id[held["id"]]["reason"] == "TRAINING_ALLOWED"
            assert by_id[held["id"]]["delivered_at"] == "" and by_id[held["id"]]["handled_by"] == ""
            public = by_id[delivered["id"]]
            assert (public["status"], public["decision"], public["reason"]) == ("DELIVERED", "ALLOW", "PUBLIC_TRANSFER_ALLOWED")
            assert public["handled_by"] == "Privora local stand-in" and public["delivered_at"]
            assert public["document_title"] == '\'=HYPERLINK("http://evil.example","Note, été")'
            assert (public["actor_id"], public["workflow_id"], public["provider_name"]) == ("ana", "ana-public", "Coder")
            assert public["policy_version"] == "1" and public["rule_version"] == "1"

            exported = await http.get("/api/audit/export?format=json")
            assert exported.headers["content-disposition"].endswith('.json"')
            body = json.loads(exported.content)
            assert body["count"] == 2 and body["truncated"] is False and body["workspace"] == "sandbox"
            tasks = {item["task_id"]: item for item in body["tasks"]}
            assert tasks[held["id"]]["reason"] == "TRAINING_ALLOWED" and tasks[delivered["id"]]["handled_by"] == "Privora local stand-in"
            waiting = [e for e in tasks[held["id"]]["events"] if e["status"] == "WAITING_POLICY"][0]
            assert next(step for step in waiting["trace"] if step["check"] == "training")["result"] == "FAIL"
            assert [e["status"] for e in tasks[delivered["id"]]["events"]] == ["QUEUED", "ADMITTED", "DELIVERED"]

            # Capped, newest first.
            monkeypatch.setattr(app_module, "AUDIT_EXPORT_LIMIT", 1)
            capped = await http.get("/api/audit/export?format=json")
            assert capped.headers["x-privora-export-truncated"] == "true"
            assert [item["task_id"] for item in json.loads(capped.content)["tasks"]] == [delivered["id"]]


async def test_anthropic_receiver_without_a_key_falls_back_and_says_so(harness):
    build, _, db_factory = harness

    def anthropic_coder(registry):
        registry.providers[0].receiver = "anthropic"

    app = build(environment="production", registry_edit=anthropic_coder)   # no ANTHROPIC_API_KEY: nothing is sent out
    queue = app.state.queue
    async with app.router.lifespan_context(app):
        await app.state.refresh("coder")
        task = queue.submit("ana", "ana-public", "public-note", "p1")
        await drain(queue)
        status = await mcp_call(app, TOKENS["ana"], "get_task_status", {"task_id": task["id"]})
        assert status.structuredContent["status"] == "DELIVERED"
        assert status.structuredContent["delivery"] == {"provider": "Coder", "left_this_machine": False,
                                                        "handled_by": "Privora local stand-in (Anthropic unavailable)"}
        with db_factory() as db:
            result = db.get(Receipt, task["id"]).result
        assert result["kind"] == "summary" and result["fallback_reason"] == "no API key configured"


def test_anthropic_settings_come_from_the_workspace_env_file(monkeypatch, tmp_path):
    config = tmp_path / "ws.env"
    monkeypatch.setenv("PRIVORA_LIVE_CONFIG", str(config))
    base = (f"LIVE_ADMIN_SECRET={ADMIN}\nLIVE_MCP_SECRET={MCP}\nLIVE_WORKSPACE=sandbox\n"
            "LIVE_DATABASE_URL=postgresql+psycopg://privora_sandbox:x@localhost/privora_sandbox\n")
    config.write_text(base)
    settings = LiveSettings.load()
    assert settings.anthropic_api_key == "" and settings.anthropic_model == "claude-sonnet-5-5"
    config.write_text(base + "ANTHROPIC_API_KEY=sk-test-not-a-real-key\nANTHROPIC_MODEL=claude-opus-5-5\n")
    settings = LiveSettings.load()
    assert (settings.anthropic_api_key, settings.anthropic_model) == ("sk-test-not-a-real-key", "claude-opus-5-5")
    assert "sk-test-not-a-real-key" not in repr(settings)
    config.write_text(base + "ANTHROPIC_MODEL=not a model\n")
    with pytest.raises(ValueError, match="ANTHROPIC_MODEL"):
        LiveSettings.load()


async def test_a_policy_change_that_holds_work_is_announced_once(harness):
    import json

    build, policies, db_factory = harness
    posts = []

    def webhook(request):
        posts.append(json.loads(request.content))
        return httpx.Response(200)

    app = build(settings_overrides={"alert_webhook": "https://hooks.example/privora", "dashboard_url": "https://privora.example"},
                alert_transport=httpx.MockTransport(webhook))
    queue, refresh = app.state.queue, app.state.refresh
    async with app.router.lifespan_context(app):
        await refresh("coder")
        queue.submit("ana", "ana-review", "secret-code", "before")
        await drain(queue)
        await app.state.alerts.drain()
        assert posts == []                                  # nothing held, nothing sent

        policies["coder"] = TRAINING
        change_id = (await refresh("coder"))["change_id"]
        queue.submit("ana", "ana-review", "secret-code", "c1")
        queue.submit("ana", "ana-public", "public-note", "p1")
        await drain(queue)
        await app.state.alerts.drain()
        assert len(posts) == 1
        message = posts[0]
        assert message["provider"] == {"id": "coder", "name": "Coder"} and message["held_tasks"] == 1
        assert message["change"]["id"] == change_id and message["change"]["previous_version"] == 1
        assert [item["topic"] for item in message["change"]["what_changed"]] == ["AI training"]
        assert message["link"] == f"https://privora.example/#/sandbox/changes/{change_id}"
        assert "holding 1 confidential task for Coder" in message["text"]

        queue.submit("ana", "ana-review", "secret-code", "c2")   # more work held by the same change: no second message
        await drain(queue)
        queue.reconcile_waiting()
        await app.state.alerts.drain()
        assert len(posts) == 1


async def test_a_failing_webhook_never_affects_decisions(harness):
    build, policies, db_factory = harness
    attempts = []

    def broken(request):
        attempts.append(request)
        raise httpx.ConnectError("unreachable", request=request)

    app = build(settings_overrides={"alert_webhook": "https://hooks.example/down"}, alert_transport=httpx.MockTransport(broken))
    queue, refresh = app.state.queue, app.state.refresh
    async with app.router.lifespan_context(app):
        await refresh("coder")
        policies["coder"] = TRAINING
        await refresh("coder")
        queue.submit("ana", "ana-review", "secret-code", "c1")
        queue.submit("ana", "ana-public", "public-note", "p1")
        await drain(queue)
        await app.state.alerts.drain()
        assert len(attempts) == 1
        assert statuses(db_factory)["c1"] == ("WAITING_POLICY", "TRAINING_ALLOWED")
        assert statuses(db_factory)["p1"][0] == "DELIVERED"
        policies["coder"] = SAFE
        await refresh("coder")
        await drain(queue)
        assert statuses(db_factory)["c1"][0] == "DELIVERED"


def test_alert_webhook_must_be_https():
    from privora.alerts import check_webhook_url

    check_webhook_url("https://hooks.example/x")
    check_webhook_url("http://127.0.0.1:9000/hook")
    with pytest.raises(ValueError):
        check_webhook_url("http://hooks.example/x")


async def test_admin_edits_the_rule_as_new_versions(harness):
    build, policies, db_factory = harness
    app = build()   # Sandbox registry: automatic approval on, rule v1 allows 30 days' retention; policies keep 14
    queue, refresh = app.state.queue, app.state.refresh
    base = {"training": ["PROHIBITED", "OPT_IN"], "sharing": ["NONE", "SERVICE_PROVIDERS_ONLY"],
            "human_review": ["NONE", "ABUSE_ONLY"], "public_allowed": True}
    async with app.router.lifespan_context(app), \
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as http:
        headers = {"X-Privora-Live": "1"}
        assert (await http.post("/api/rules", json=base | {"retention_max_days": 7, "reason": "no session"})).status_code == 401
        await http.post("/api/session", json={"secret": ADMIN}, headers=headers)
        auth = headers | {"Cookie": "privora_session=" + http.cookies.get("privora_session", path="/api/ws/sandbox")}
        await refresh("coder")
        await refresh("helpdesk")
        queue.submit("ana", "ana-review", "secret-code", "before")
        await drain(queue)
        assert statuses(db_factory)["before"][0] == "DELIVERED"

        # Bad input is refused; a missing mutation header is refused; repeating the current rule is refused.
        assert (await http.post("/api/rules", headers=auth, json=base | {"training": ["SOMETIMES"], "retention_max_days": 7,
                                                                           "reason": "Typo in the training value"})).status_code == 422
        assert (await http.post("/api/rules", headers={"Cookie": auth["Cookie"]},
                                json=base | {"retention_max_days": 7, "reason": "Missing the header"})).status_code == 403
        assert (await http.post("/api/rules", headers=auth, json=base | {"retention_max_days": 30,
                                                                           "reason": "Same as the current rule"})).status_code == 409

        # A reviewer attests to Helpdesk; then a stricter rule: 7 days. Automatic approvals that no longer meet it
        # are withdrawn (Coder); the reviewer's attestation stays (Helpdesk).
        with db_factory() as db:
            version = db.get(Service, "helpdesk").current_version
        assert (await http.post("/api/services/helpdesk/review", headers=auth,
                                json={"version": version, "evidence": "Contract caps retention at 7 days."})).status_code == 200
        stricter = await http.post("/api/rules", headers=auth, json=base | {"retention_max_days": 7, "summary": "Keep it a week",
                                                                              "reason": "Legal asked for a one-week maximum"})
        assert stricter.status_code == 200 and stricter.json()["version"] == 2 and stricter.json()["approvals_withdrawn"] == 1
        with db_factory() as db:
            assert db.get(Service, "coder").status == "REVIEW_REQUIRED" and db.get(Service, "coder").reason == "RULE_CHANGED"
            assert db.get(Service, "helpdesk").status == "APPROVED"
        queue.submit("ana", "ana-review", "secret-code", "under-v2")
        queue.submit("ana", "ana-public", "public-note", "public-under-v2")
        await drain(queue)
        assert statuses(db_factory)["under-v2"] == ("WAITING_POLICY", "RETENTION_EXCEEDS_LIMIT")
        assert statuses(db_factory)["public-under-v2"][0] == "DELIVERED"

        # A looser rule approves Coder again at once (automatic approval) and releases the held work.
        looser = await http.post("/api/rules", headers=auth, json=base | {"retention_max_days": 30,
                                                                            "reason": "Back to thirty days after review"})
        assert looser.status_code == 200 and looser.json()["version"] == 3 and looser.json()["providers_approved"] == 1
        await drain(queue)
        assert statuses(db_factory)["under-v2"][0] == "DELIVERED"

        rules = (await http.get("/api/rules", headers=auth)).json()
        assert [r["version"] for r in rules] == [3, 2, 1] and rules[0]["current"] and not rules[1]["current"]
        assert rules[1]["reason"] == "Legal asked for a one-week maximum" and rules[1]["created_by"] == "dashboard"
        assert rules[1]["requirements"]["CONFIDENTIAL"]["retention_max_days"] == 7 and rules[2]["created_by"] == "config"
        with db_factory() as db:   # earlier decisions still name the rule version they were made under
            first = db.scalar(select(Task).where(Task.client_task_id == "before"))
            assert first.rule_version == 1

    # A restart with the same registry file (rule version 1) keeps the dashboard's version 3.
    app = build()
    async with app.router.lifespan_context(app):
        from privora.db import Rule
        with db_factory() as db:
            assert db.get(Rule, "test-rule").current_version == 3


async def test_change_groups_held_work_and_can_cancel_it(harness):
    build, policies, db_factory = harness
    app = build()
    queue, refresh = app.state.queue, app.state.refresh
    async with app.router.lifespan_context(app), admin_client(app) as http:
        await refresh("coder")
        await refresh("helpdesk")
        policies["coder"] = TRAINING
        change_id = (await refresh("coder"))["change_id"]
        for key in ("h1", "h2", "h3"):
            queue.submit("ana", "ana-review", "secret-code", key)
        queue.submit("ana", "ana-public", "public-note", "pub")
        queue.submit("ben", "ben-triage", "ticket", "other")
        await drain(queue)

        detail = (await http.get(f"/api/changes/{change_id}")).json()
        assert [(g["resource"]["id"], g["count"]) for g in detail["held_groups"]] == [("secret-code", 3)]
        assert detail["held_groups"][0]["actor"]["id"] == "ana"

        # The task list filters by change and classification and reports the total for paging.
        listed = await http.get(f"/api/tasks?change={change_id}&limit=2")
        assert listed.headers["X-Total-Count"] == "3" and len(listed.json()) == 2
        assert len((await http.get(f"/api/tasks?change={change_id}&limit=2&offset=2")).json()) == 1
        public = await http.get("/api/tasks?classification=PUBLIC")
        assert public.headers["X-Total-Count"] == "1" and public.json()[0]["client_task_id"] == "pub"

        assert (await http.post("/api/changes/999999/cancel-held")).status_code == 404
        assert (await http.post(f"/api/changes/{change_id}/cancel-held", headers={"X-Privora-Live": ""})).status_code == 403
        cancelled = await http.post(f"/api/changes/{change_id}/cancel-held")
        assert cancelled.status_code == 200 and cancelled.json() == {"cancelled": 3}
        state = statuses(db_factory)
        assert {state[k] for k in ("h1", "h2", "h3")} == {("CANCELLED", "CANCELLED_BY_REVIEWER")}
        assert state["pub"][0] == "DELIVERED" and state["other"][0] == "DELIVERED"
        assert (await http.get(f"/api/changes/{change_id}")).json()["held_groups"] == []


async def test_activity_counts_decisions_per_minute_and_marks_changes(harness):
    build, policies, db_factory = harness
    app = build()
    queue, refresh = app.state.queue, app.state.refresh
    async with app.router.lifespan_context(app), admin_client(app) as http:
        await refresh("coder")
        await refresh("helpdesk")
        queue.submit("ana", "ana-review", "secret-code", "ok")
        await drain(queue)
        policies["coder"] = TRAINING
        change_id = (await refresh("coder"))["change_id"]
        queue.submit("ana", "ana-review", "secret-code", "held")
        queue.submit("ben", "ben-triage", "ticket", "other")
        await drain(queue)

        body = (await http.get("/api/activity?minutes=10")).json()
        assert body["minutes"] == 10 and len(body["buckets"]) == 10
        totals = {kind: sum(b[kind] for b in body["buckets"]) for kind in ("delivered", "held", "blocked")}
        assert totals == {"delivered": 2, "held": 1, "blocked": 0}
        assert [(c["id"], c["service"], c["enforcement"]) for c in body["changes"]] == [(change_id, "Coder", "REVIEW_REQUIRED")]

        only = (await http.get("/api/activity?minutes=10&provider=helpdesk")).json()
        assert sum(b["delivered"] for b in only["buckets"]) == 1 and only["changes"] == []
        assert (await http.get("/api/activity")).status_code == 200
async def test_blast_radius_says_exactly_what_left_under_each_version(harness):
    build, policies, db_factory = harness
    app = build(auto_authorize=False)
    queue, refresh = app.state.queue, app.state.refresh
    async with app.router.lifespan_context(app), admin_client(app) as http:
        await refresh("coder")
        evidence = {"version": 1, "evidence": "Enterprise agreement section 4 excludes our data from training."}
        assert (await http.post("/api/services/coder/review", json=evidence)).status_code == 200
        for key in ("c1", "c2"):
            queue.submit("ana", "ana-review", "secret-code", key)
        queue.submit("ana", "ana-public", "public-note", "p1")
        await drain(queue)

        policies["coder"] = TRAINING            # the terms change: training is now allowed
        await refresh("coder")
        queue.submit("ana", "ana-review", "secret-code", "c3")
        await drain(queue)

        radius = (await http.get("/api/services/coder/blast-radius")).json()
        assert radius["current_version"] == 2 and radius["approved_version"] is None
        first = next(item for item in radius["versions"] if item["version"] == 1)
        assert (first["deliveries"], first["confidential_deliveries"], first["confidential_documents"]) == (3, 2, 1)
        secret = next(item for item in first["documents"] if item["id"] == "secret-code")
        assert secret["deliveries"] == 2 and secret["agents"] == ["Ana"] and secret["bytes"] > 0
        assert first["agents"][0]["id"] == "ana" and first["until"] is not None
        assert all(item["version"] != 2 for item in radius["versions"])    # nothing has left under v2
        assert radius["held"]["tasks"] == 1 and radius["held"]["documents"][0]["id"] == "secret-code"
        assert {item["id"] for item in radius["registered"]["documents"]} >= {"secret-code", "public-note"}

        only = (await http.get("/api/services/coder/blast-radius?version=1")).json()
        assert [item["version"] for item in only["versions"]] == [1]
        assert (await http.get("/api/services/nobody/blast-radius")).status_code == 404
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as anonymous:
            assert (await anonymous.get("/api/services/coder/blast-radius")).status_code == 401


async def test_privacy_autopilot_preview_keeps_no_raw_text(harness):
    build, _, _ = harness
    app = build()
    text = "Customer John Smith, email john.smith@gmail.com, password is Hunter2pass, account 482917."
    async with app.router.lifespan_context(app), admin_client(app) as http:
        config = (await http.get("/api/sanitize/config")).json()
        assert config["enforcement"] == "preview" and {a["id"] for a in config["agents"]} >= {"ana", "ben"}
        assert {d["id"] for d in config["destinations"]} >= {"crm", "external-ai"}

        result = (await http.post("/api/sanitize/preview", json={"text": text, "agent": "ana", "destination": "external-ai"})).json()
        assert result["decision"] == "BLOCK"                        # a password never leaves
        assert "Hunter2pass" not in result["sanitised"] and "[EMAIL_01]" in result["sanitised"]
        assert result["session"]["enforcement"] == "preview"

        allowed = (await http.post("/api/sanitize/preview", json={"text": "Public release notes for 2.1.", "record": False})).json()
        assert allowed["decision"] == "ALLOW"

        history = await http.get("/api/sanitize/sessions")
        sessions = history.json()
        assert len(sessions) == 1 and sessions[0]["decision"] == "BLOCK" and sessions[0]["findings"] == 4 and sessions[0]["source"] == "text"
        # Metadata only: neither the text nor any detected value is kept.
        for secret in ("John Smith", "john.smith@gmail.com", "Hunter2pass", "482917", "Customer"):
            assert secret not in history.text

        assert (await http.post("/api/sanitize/preview", json={"text": "x" * 200001})).status_code == 422
        named = (await http.post("/api/sanitize/preview", json={"text": "Mail jo@example.com", "source": "file", "file_type": "csv"})).json()
        assert named["session"]["source"] == "file" and named["session"]["file_type"] == "csv"
        assert (await http.post("/api/sanitize/preview", json={"text": "hi", "source": "file", "file_type": "../x"})).status_code == 422
        assert (await http.post("/api/sanitize/preview", json={"text": "hi", "destination": "mars"})).status_code == 422
        assert (await http.post("/api/sanitize/preview", json={"text": "hi", "rules": {"personal": "launch"}})).status_code == 422
        assert (await http.post("/api/sanitize/preview", json={"text": "hi"}, headers={"X-Privora-Live": ""})).status_code == 403
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as anonymous:
            assert (await anonymous.get("/api/sanitize/sessions")).status_code == 401


async def test_api_docs_are_off_unless_switched_on(harness):
    build, _, _ = harness
    for overrides, expected in (({}, 404), ({"api_docs": True}, 200)):
        app = build(settings_overrides=overrides)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as http:
                for path in ("/docs", "/redoc", "/openapi.json"):
                    assert (await http.get(path)).status_code == expected, (path, overrides)
