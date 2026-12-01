"""Workspace separation: nothing done in one workspace changes another."""
import httpx
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from privora.app import create_app
from privora.db import Change, Service, Version, sessions
from privora.live_config import LiveSettings
from privora.models import Task
from tests.test_workspace import SAFE, TRAINING, drain, registry_for


def instance(tmp_path, name, policies, tokens, admin):
    url = f"sqlite:///{(tmp_path / f'{name}.db').as_posix()}"
    config = Config("alembic.ini")
    config.attributes["database_url"] = url
    command.upgrade(config, "head")

    async def fetch(target, hosts, fixture_ca=""):
        return target, policies[target.split("/p/")[1].split("/")[0]]

    folder = tmp_path / name
    folder.mkdir()
    registry = registry_for(folder)
    registry.workspace.environment = name
    settings = LiveSettings(url, admin, f"{name}-mcp-secret-not-real-xxxxxx", frozenset({"policy.example"}),
                            workspace="sandbox", actor_tokens=tokens)
    return create_app(settings, registry, fetch=fetch, schedule=False), sessions(url)


def snapshot(db_factory):
    with db_factory() as db:
        return {
            "services": sorted((s.id, s.status, s.current_version, s.approved_version) for s in db.scalars(select(Service))),
            "versions": sorted((v.service_id, v.number, v.digest) for v in db.scalars(select(Version))),
            "changes": len(list(db.scalars(select(Change)))),
            "tasks": sorted((t.client_task_id, t.status) for t in db.scalars(select(Task))),
        }


async def test_sandbox_activity_leaves_production_untouched_and_back(tmp_path):
    sandbox_terms, production_terms = {"coder": SAFE, "helpdesk": SAFE}, {"coder": SAFE, "helpdesk": SAFE}
    sandbox, sandbox_db = instance(tmp_path, "sandbox", sandbox_terms,
                                   {"ana": "sandbox-ana-token-000000001", "ben": "sandbox-ben-token-000000002"}, "sandbox-admin-secret-not-real")
    production, production_db = instance(tmp_path, "production", production_terms,
                                         {"ana": "production-ana-token-00001", "ben": "production-ben-token-00002"}, "production-admin-secret-x")
    async with sandbox.router.lifespan_context(sandbox), production.router.lifespan_context(production):
        await production.state.refresh("coder")
        production.state.queue.submit("ana", "ana-review", "secret-code", "p1")
        await drain(production.state.queue)
        before = snapshot(production_db)

        # Sandbox: change terms, hold work, approve by review, deliver.
        await sandbox.state.refresh("coder")
        sandbox_terms["coder"] = TRAINING
        await sandbox.state.refresh("coder")
        sandbox.state.queue.submit("ana", "ana-review", "secret-code", "s1")
        await drain(sandbox.state.queue)
        transport = httpx.ASGITransport(app=sandbox)
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as http:
            headers = {"X-Privora-Live": "1"}
            assert (await http.post("/api/session", json={"secret": "sandbox-admin-secret-not-real"}, headers=headers)).status_code == 200
            cookie = http.cookies.get("privora_session", path="/api/ws/sandbox")
            auth = headers | {"Cookie": f"privora_session={cookie}"}
            assert (await http.post("/api/services/coder/review", headers=auth,
                                    json={"version": 2, "evidence": "Sandbox-only attestation for testing."})).status_code == 200
        await drain(sandbox.state.queue)
        assert snapshot(production_db) == before

        # Credentials from one workspace are refused by the other.
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=production), base_url="http://localhost") as http:
            assert (await http.get("/api/services", headers={"Cookie": f"privora_session={cookie}"})).status_code == 401
            assert (await http.post("/api/session", json={"secret": "sandbox-admin-secret-not-real"},
                                    headers={"X-Privora-Live": "1"})).status_code == 401
            refused = await http.post("/mcp/", json={}, headers={"Authorization": "Bearer sandbox-ana-token-000000001"})
            assert refused.status_code == 401

        # And the other way round.
        sandbox_before = snapshot(sandbox_db)
        production_terms["coder"] = TRAINING
        await production.state.refresh("coder")
        production.state.queue.submit("ana", "ana-review", "secret-code", "p2")
        await drain(production.state.queue)
        assert snapshot(sandbox_db) == sandbox_before
