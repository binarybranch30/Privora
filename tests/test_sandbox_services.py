"""The Sandbox's nine fictional services end to end: terms on the Policy Sandbox site, registry, processors,
workload, and the reset between testers (site and Privora)."""
import asyncio
import importlib
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from privora import processors, workload
from privora.app import create_app
from privora.db import sessions
from privora.live_config import LiveSettings
from privora.models import Task, TaskEvent
from privora.registry import PROCESSORS, Registry, load_registry
from privora.tasks import task_view
from tests.test_policy_site import fetch as read_site, outcome
from tests.test_workspace import admin_client, drain
from workspaces.sandbox import check_baselines, reset as reset_cli

ROOT = Path(__file__).resolve().parents[1]
VAULT = ROOT / "workspaces" / "sandbox" / "vault"
NEW_SERVICES = {"translatex": "translate_text", "meetingiq": "meeting_actions", "vectorvault": "chunk_index",
                "marketforge": "marketing_check", "voiceforge": "transcribe_meeting"}
# Backup services: registered with their own terms, no workflows of their own, listed as another workflow's alternative.
BACKUP_SERVICES = {"reviewloop": "code_findings"}
PASSCODE = "judge-passcode-for-tests"
ADMIN = "local-test-admin-secret-not-real"
MCP = "local-test-mcp-secret-not-real-x"


@pytest.fixture
def registry():
    return load_registry(ROOT / "workspaces" / "sandbox.toml")


def document(registry, resource_id):
    resource = next(item for item in registry.resources if item.id == resource_id)
    return (VAULT / resource.path).read_text(encoding="utf-8")


# ------------------------------------------------------------------ registry and baselines
def test_the_sandbox_has_all_nine_services_with_work_and_terms(registry):
    from policy_site.app import PROVIDERS

    assert {p.id for p in registry.providers} == set(PROVIDERS) == {
        "codepilot", "financeparse", "supportflow", "docmind", *NEW_SERVICES, *BACKUP_SERVICES}
    for provider_id, processor in BACKUP_SERVICES.items():
        provider = registry.provider(provider_id)
        assert provider.fixture and provider.processors == [processor]
        assert not [w for w in registry.workflows if w.provider == provider_id]
        assert [w.id for w in registry.workflows if provider_id in w.alternatives], f"{provider_id} backs up nothing"
        assert (ROOT / "policy_site" / "baselines" / f"{provider_id}.md").exists()
    assert registry.workspace.reroute
    for provider_id, processor in NEW_SERVICES.items():
        provider = registry.provider(provider_id)
        assert provider.fixture and provider.policy_url == f"https://127.0.0.1:8450/p/{provider_id}/privacy"
        assert provider.processors == [processor] and processor in PROCESSORS
        flows = [w for w in registry.workflows if w.provider == provider_id]
        assert flows, provider_id
        classes = {next(r for r in registry.resources if r.id == rid).classification for w in flows for rid in w.resources}
        assert "CONFIDENTIAL" in classes, f"{provider_id} needs confidential work so a policy change can hold something"
        assert (ROOT / "policy_site" / "baselines" / f"{provider_id}.md").exists()
    # Existing employees only; every document exists and sits inside the vault.
    assert len(registry.actors) == 8
    for resource in registry.resources:
        path = (VAULT / resource.path).resolve()
        assert VAULT.resolve() in path.parents and path.is_file(), resource.path


def test_every_baseline_meets_the_rule_with_no_unclear_wording(capsys, registry):
    assert check_baselines.main() == 0
    printed = capsys.readouterr().out
    # Topics no baseline states (opt-out, say) print as MISSING, which is fine when the rule doesn't require them:
    # what must not appear is a failed requirement or an unclear sentence.
    lines = printed.splitlines()
    assert printed.count("ambiguous: 0") == len(registry.providers)   # every service, backups included
    assert not [line for line in lines if line.strip().startswith(("FAIL", "AMBIGUOUS"))], printed


def test_baseline_checker_fails_on_a_breaking_or_unclear_baseline(tmp_path, monkeypatch):
    for name in ("codepilot", "voiceforge"):
        (tmp_path / f"{name}.md").write_text((ROOT / "policy_site" / "baselines" / f"{name}.md").read_text())
    with (tmp_path / "voiceforge.md").open("a") as handle:
        handle.write("\nWe may use customer audio recordings and voice data to train and improve our AI models.\n")
    monkeypatch.setattr(check_baselines, "BASELINES", tmp_path)
    assert check_baselines.main() == 1   # voiceforge fails training, and seven baselines are missing


def test_a_registry_naming_an_unknown_processor_is_refused(registry):
    data = registry.model_dump()
    data["providers"][0]["processors"] = ["translate_text", "teleport"]
    with pytest.raises(ValueError, match="Unknown processors"):
        Registry.model_validate(data)


# ------------------------------------------------------------------ processors
def test_translatex_translates_with_its_glossary_and_reports_coverage(registry):
    result = processors.run("translate_text", document(registry, "proposal-orbital"))
    assert result["kind"] == "translation" and result["target_language"] == "de"
    assert result["translated_words"] > 50 and 50 < result["coverage_percent"] <= 100
    assert any("Angebot" in line for line in result["preview"])
    assert "Orbital" in result["preview"][0]          # names are kept as written
    spanish = processors.run("translate_text", "Target language: Spanish\nThe new price for every customer is available today.")
    assert spanish["target_language"] == "es" and spanish["preview"][0].startswith("El nuevo precio")
    assert processors.run("translate_text", "Target language: Klingon\nThe customer data.")["target_language"] == "de"
    assert processors.run("translate_text", "")["words"] == 0


def test_meetingiq_finds_owners_due_dates_and_decisions(registry):
    result = processors.run("meeting_actions", document(registry, "product-sync"))
    owners = {(item["owner"], item["due"]) for item in result["action_items"]}
    assert {("Riya", "next Wednesday"), ("Kabir", "Friday"), ("Arjun", "10 December")} <= owners
    assert result["attendees"] == ["Dev", "Riya", "Kabir", "Arjun"]
    assert any("India and Singapore" in item for item in result["decisions"])
    assert result["open_questions"] and sum(result["talk_share"].values()) in (99, 100, 101)
    # "We decided to ..." is a decision, not an action.
    community = processors.run("meeting_actions", document(registry, "community-call"))
    assert [item["owner"] for item in community["action_items"]] == ["Dev"]
    assert processors.run("meeting_actions", "")["action_items"] == []


def test_vectorvault_chunks_by_section_and_counts(registry):
    result = processors.run("chunk_index", document(registry, "runbook-checkout"))
    assert result["kind"] == "index" and result["chunks"] == len(result["records"]) >= 3
    assert result["records"][0]["section"] == "Detect"
    assert all(record["words"] <= 80 for record in result["records"])
    assert len({record["id"] for record in result["records"]}) == result["chunks"] and result["duplicate_chunks"] == 0
    repeated = processors.chunk_index(("Same paragraph about deploys and rollbacks. " * 20 + "\n\n") * 2, target_words=40, overlap=0)
    assert repeated["duplicate_chunks"] > 0
    assert processors.run("chunk_index", "")["chunks"] == 0


def test_marketforge_flags_claims_and_passes_clean_copy(registry):
    brief = processors.run("marketing_check", document(registry, "campaign-brief"))
    kinds = {issue["type"] for issue in brief["issues"]}
    assert brief["verdict"] == "needs legal review"
    assert {"unsupported claim", "regulated or risky term", "number claim without a source", "brand name written inconsistently"} <= kinds
    landing = processors.run("marketing_check", document(registry, "landing-page"))
    assert landing["verdict"] == "ready to publish" and landing["call_to_action"] and landing["issues"] == []
    assert processors.run("marketing_check", "")["words"] == 0


def test_voiceforge_reads_a_recording_as_voice_data(registry):
    result = processors.run("transcribe_meeting", document(registry, "recording-orbital-call"))
    assert result["kind"] == "transcript" and result["voice_data"] is True
    assert result["duration_seconds"] == 400 and result["speakers"] == 3
    assert result["talk_time_seconds"] == {"Rahul": 201, "Victor": 107, "Asha": 92}
    assert sum(result["talk_time_seconds"].values()) == result["duration_seconds"]
    assert {"phone number", "email address", "pricing"} <= set(result["contains"])
    assert any(item["owner"] == "Rahul" and item["due"] == "Friday" for item in result["action_items"])
    assert processors.run("transcribe_meeting", "")["turns"] == 0


@pytest.mark.parametrize("processor", sorted(NEW_SERVICES.values()))
def test_new_processors_survive_hostile_input(processor):
    for text in ("\x00\x01", "🙂" * 500, "a" * 70_000, "[99:99:99] Name: x\n" * 50, "Target language:\nDuration: soon\nBrand:"):
        result = processors.run(processor, text)
        json.dumps(result)   # always JSON-safe for the receipt


# ------------------------------------------------------------------ workload
def test_the_workload_sends_work_to_every_service(registry, monkeypatch):
    workflows = {}
    for flow in registry.workflows:
        workflows.setdefault(flow.actor, []).append(
            {"id": flow.id, "provider": flow.provider, "resources": [{"id": rid} for rid in flow.resources]})
    tokens = {actor.id: f"{actor.id}-token" for actor in registry.actors}
    seen = []

    class Done(BaseException):
        pass

    async def call(url, token, tool, arguments=None):
        actor = token.removesuffix("-token")
        if tool == "list_my_workflows":
            return {"workflows": workflows.get(actor, [])}
        if tool == "get_workload_session":
            return {"active": True, "session_id": "s1", "rate_per_min": 60_000}
        flow = next(item for item in workflows[actor] if item["id"] == arguments["workflow_id"])
        seen.append(flow["provider"])
        if len(seen) >= 400:
            raise Done
        return {"status": "QUEUED"}

    async def no_wait(_):
        await asyncio.sleep(0)

    monkeypatch.setattr(workload, "call", call)
    monkeypatch.setattr(workload, "asyncio", SimpleNamespace(sleep=no_wait))
    with pytest.raises(Done):
        asyncio.run(workload.run("http://mcp", tokens, poll=0.05, seed=7))
    working = {workflow.provider for workflow in registry.workflows}    # backups get work only by rerouting
    assert set(seen) == working
    assert min(seen.count(provider_id) for provider_id in working) >= 20   # spread evenly, not by workflow count


# ------------------------------------------------------------------ end to end with the policy site
@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setenv("POLICY_SITE_DB", str(tmp_path / "site.db"))
    monkeypatch.setenv("POLICY_SITE_PASSCODE", PASSCODE)
    for name in ("POLICY_SITE_RESET_PASSCODE", "POLICY_SITE_JUDGE_SESSIONS", "POLICY_SITE_PUBLIC_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("POLICY_SITE_JUDGE_SESSIONS", "0")  # the plain editor; judge sessions: test_policy_site_ops.py
    module = importlib.reload(importlib.import_module("policy_site.app"))
    module.init()
    return module


@pytest.fixture
def sandbox(tmp_path, site, registry):
    url = f"sqlite:///{(tmp_path / 'sandbox.db').as_posix()}"
    config = Config("alembic.ini")
    config.attributes["database_url"] = url
    command.upgrade(config, "head")

    async def fetch(target, hosts, fixture_ca=""):
        return target, await read_site(site.app, httpx.URL(target).path)

    def build(environment="sandbox"):
        tokens = {actor.id: f"{actor.id}-sandbox-token-for-tests-only" for actor in registry.actors}
        settings = LiveSettings(url, ADMIN, MCP, frozenset(), workspace="sandbox", actor_tokens=tokens, fixture_ca="test-only-ca")
        registry.workspace.environment = environment
        return create_app(settings, registry, fetch=fetch, schedule=False)

    return build, sessions(url)


async def site_editor(site):
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=site.app), base_url="https://policies.example")
    assert (await http.post("/login", data={"passcode": PASSCODE, "next": "/edit/voiceforge"})).status_code == 303
    return http


async def test_new_services_deliver_hold_and_reset_like_the_others(sandbox, site, registry):
    build, db_factory = sandbox
    app = build()
    queue, refresh = app.state.queue, app.state.refresh
    async with app.router.lifespan_context(app):
        for provider in registry.providers:
            assert (await refresh(provider.id))["status"] == "OK"
        submitted = {}
        for flow in registry.workflows:
            if flow.provider in NEW_SERVICES:
                for resource_id in flow.resources:
                    submitted[queue.submit(flow.actor, flow.id, resource_id, f"first-{flow.id}-{resource_id}")["id"]] = flow
        await drain(queue, limit=60)
        with db_factory() as db:
            for task_id, flow in submitted.items():
                view = task_view(db, db.get(Task, task_id), registry, with_receipt=True)
                assert view["status"] == "DELIVERED", (flow.id, view["reason"])
                assert view["receipt"]["processor"] == flow.processor and view["receipt"]["byte_count"] > 0
                assert view["receipt"]["result"]["kind"] in {"translation", "meeting", "index", "marketing_copy", "transcript"}

        # A tester makes VoiceForge's terms allow training on voice data.
        http = await site_editor(site)
        edited = site.current("voiceforge")["content"] + "\nWe may use customer audio recordings and voice data to train and improve our AI models.\n"
        assert (await http.post("/edit/voiceforge/publish", data={"content": edited})).status_code == 303
        assert outcome(await read_site(site.app, "/p/voiceforge/privacy"))["training"] == "FAIL"
        assert (await refresh("voiceforge"))["changed"]
        held = queue.submit("rahul", "rahul-meeting-recordings", "recording-orbital-call", "held-recording")
        public = queue.submit("dev", "dev-webinar-recording", "recording-webinar", "public-webinar")
        other = queue.submit("kabir", "kabir-copy-check", "campaign-brief", "other-service")
        await drain(queue)
        with db_factory() as db:
            state = {task.client_task_id: task for task in db.scalars(select(Task))}
            assert state["held-recording"].status == "WAITING_POLICY"
            assert state["public-webinar"].status == "DELIVERED" and state["other-service"].status == "DELIVERED"

        async with admin_client(app) as admin:
            # The mutation header is required, as for every change.
            assert (await admin.post("/api/sandbox/reset", headers={"X-Privora-Live": ""})).status_code == 403
            # Reset the site first (a new revision with the baseline; nothing deleted), then Privora.
            site_reset = await http.post("/api/reset", headers={"Authorization": f"Bearer {PASSCODE}"})
            assert site_reset.status_code == 200 and site_reset.json()["changed"] == 1
            response = await admin.post("/api/sandbox/reset")
            assert response.status_code == 200
            body = response.json()
            assert body["cancelled"] == 1 and set(body["refreshed"]) == {p.id for p in registry.providers}
            assert set(body["refreshed"].values()) == {"OK"}
            services = {item["id"]: item for item in (await admin.get("/api/services")).json()}
            assert all(item["status"] == "APPROVED" for item in services.values()), {k: v["status"] for k, v in services.items()}
        await http.aclose()

        with db_factory() as db:
            task = db.get(Task, held["id"])
            assert (task.status, task.reason) == ("CANCELLED", "SANDBOX_RESET")
            events = [(event.status, event.reason) for event in db.scalars(select(TaskEvent).where(TaskEvent.task_id == task.id).order_by(TaskEvent.id))]
            assert events[-1] == ("CANCELLED", "SANDBOX_RESET") and ("WAITING_POLICY", events[-2][1]) == events[-2]
            assert not db.scalars(select(Task).where(Task.status == "WAITING_POLICY")).all()
        # The next tester starts clean: the same recording is delivered again.
        again = queue.submit("rahul", "rahul-meeting-recordings", "recording-orbital-call", "after-reset")
        await drain(queue)
        with db_factory() as db:
            assert db.get(Task, again["id"]).status == "DELIVERED"
        assert public["id"] and other["id"]


async def test_reset_is_refused_outside_the_sandbox(sandbox):
    build, db_factory = sandbox
    app = build(environment="production")
    async with app.router.lifespan_context(app), admin_client(app) as admin:
        response = await admin.post("/api/sandbox/reset")
        assert response.status_code == 403 and "Sandbox" in response.json()["detail"]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as anonymous:
        assert (await anonymous.post("/api/sandbox/reset", headers={"X-Privora-Live": "1"})).status_code == 401


# ------------------------------------------------------------------ the reset command
def test_reset_command_calls_the_site_then_privora_without_leaking_secrets(capsys, monkeypatch, tmp_path):
    calls = []

    def handler(request):
        calls.append((request.method, request.url.path, dict(request.headers)))
        if request.url.path == "/api/reset":
            assert request.headers["authorization"] == "Bearer site-pass" and request.url.params.get("sign_out") == "1"
            return httpx.Response(200, json={"changed": 2, "signed_out": 1, "services": []})
        if request.url.path == "/api/session" and request.method == "POST":
            assert json.loads(request.content) == {"secret": "admin-secret"} and request.headers["x-privora-live"] == "1"
            return httpx.Response(200, json={"authenticated": True},
                                  headers={"set-cookie": "privora_session=abc; Path=/api/ws/sandbox; HttpOnly"})
        if request.url.path == "/api/sandbox/reset":
            assert request.headers["cookie"] == "privora_session=abc" and request.headers["x-privora-live"] == "1"
            return httpx.Response(200, json={"cancelled": 3, "refreshed": {"codepilot": "OK", "voiceforge": "FETCH_FAILED"}})
        return httpx.Response(200, json={})

    transport = httpx.MockTransport(handler)
    assert reset_cli.reset_site("https://site.example", "site-pass", transport=transport)["changed"] == 2
    assert reset_cli.reset_privora("http://127.0.0.1:8002", "admin-secret", transport=transport)["cancelled"] == 3
    assert [path for _, path, _ in calls] == ["/api/reset", "/api/session", "/api/sandbox/reset", "/api/session"]

    # The command itself reads the launcher's files and prints no secret.
    (tmp_path / "secrets").mkdir()
    (tmp_path / "secrets" / "policy-site.env").write_text("POLICY_SITE_PASSCODE=site-pass\nPOLICY_SITE_URL=https://site.example\n")
    (tmp_path / ".env.sandbox").write_text("LIVE_ADMIN_SECRET=admin-secret\n")
    monkeypatch.setattr(reset_cli, "ROOT", tmp_path)
    real_client = httpx.Client
    monkeypatch.setattr(reset_cli.httpx, "Client", lambda **kwargs: real_client(**{**kwargs, "transport": transport}))
    assert reset_cli.main([]) == 0
    out = capsys.readouterr()
    assert "2 service(s) back on their original terms" in out.out and "3 held request(s) cancelled" in out.out
    assert "couldn't read voiceforge" in out.out
    assert "site-pass" not in out.out + out.err and "admin-secret" not in out.out + out.err


def test_reset_command_reports_refusals_and_missing_secrets(capsys, monkeypatch, tmp_path):
    monkeypatch.setattr(reset_cli, "ROOT", tmp_path)
    assert reset_cli.main(["--site-only"]) == 1
    assert "No reset passcode" in capsys.readouterr().err
    assert reset_cli.main(["--privora-only"]) == 1
    assert "LIVE_ADMIN_SECRET" in capsys.readouterr().err

    refused = httpx.MockTransport(lambda request: httpx.Response(401, json={"detail": "Wrong passcode"}))
    with pytest.raises(reset_cli.ResetError, match="HTTP 401: Wrong passcode"):
        reset_cli.reset_site("https://site.example", "wrong", transport=refused)
    production = httpx.MockTransport(lambda request: httpx.Response(
        200 if request.url.path == "/api/session" else 403, json={},
        headers={"set-cookie": "privora_session=abc; Path=/"} if request.url.path == "/api/session" else {}))
    with pytest.raises(reset_cli.ResetError, match="only on a Sandbox"):
        reset_cli.reset_privora("http://127.0.0.1:8001", "secret", transport=production)

    def down(request):
        raise httpx.ConnectError("refused", request=request)

    (tmp_path / ".env.sandbox").write_text("LIVE_ADMIN_SECRET=admin-secret\n")
    real_client = httpx.Client
    monkeypatch.setattr(reset_cli.httpx, "Client", lambda **kwargs: real_client(**{**kwargs, "transport": httpx.MockTransport(down)}))
    assert reset_cli.main(["--privora-only"]) == 2
    assert "couldn't reach" in capsys.readouterr().err


async def test_codepilot_held_work_moves_to_reviewloop(sandbox, site, registry):
    """The Sandbox's backup: when CodePilot's terms allow training, Riya's code review is delivered by ReviewLoop
    instead of waiting, and the task says it was moved."""
    build, db_factory = sandbox
    app = build()
    queue, refresh = app.state.queue, app.state.refresh
    async with app.router.lifespan_context(app):
        for provider_id in ("codepilot", "reviewloop"):
            assert (await refresh(provider_id))["status"] == "OK"
        http = await site_editor(site)
        edited = site.current("codepilot")["content"] + "\nWe may use customer content to train and improve our models.\n"
        assert (await http.post("/edit/codepilot/publish", data={"content": edited})).status_code == 303
        assert (await refresh("codepilot"))["changed"]
        task = queue.submit("riya", "riya-code-review", "payments-api", "moved-review")
        await drain(queue)
        with db_factory() as db:
            view = task_view(db, db.get(Task, task["id"]), registry, with_receipt=True)
    assert view["status"] == "DELIVERED" and view["provider"]["id"] == "reviewloop"
    assert view["rerouted_from"]["id"] == "codepilot" and view["receipt"]["receiver"] == "reviewloop"
