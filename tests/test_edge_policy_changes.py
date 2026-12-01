"""Edge cases for policy changes over time (privora/policy_state.py, privora/engine.py, review API)."""
from contextlib import asynccontextmanager

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select

from privora.app import create_app
from privora.db import Service, Version, sessions
from privora.live_config import LiveSettings
from privora.models import Task
from tests.test_workspace import (  # noqa: F401 - harness is a fixture
    ADMIN, MCP, SAFE, TOKENS, TRAINING, drain, harness, registry_for, statuses,
)

UNCLEAR_A = SAFE + " Some content may be retained for an extended period."
UNCLEAR_B = SAFE + " Customer content may be kept for a reasonable period."
RETENTION_365 = TRAINING.replace("We retain customer content for 14 days.", "We retain customer content for 365 days.")


@asynccontextmanager
async def signed_in(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as http:
        headers = {"X-Privora-Live": "1"}
        assert (await http.post("/api/session", json={"secret": ADMIN}, headers=headers)).status_code == 200
        yield http, headers | {"Cookie": "privora_session=" + http.cookies.get("privora_session", path="/api/ws/sandbox")}


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="EDGE-16: reviewer attestation carries forward to a version with different unclear wording")
async def test_attestation_does_not_cover_new_unclear_wording(harness):
    build, policies, db_factory = harness
    policies["coder"] = UNCLEAR_A
    app = build(auto_authorize=False)            # Production behaviour: a reviewer approves each version
    queue, refresh = app.state.queue, app.state.refresh
    async with app.router.lifespan_context(app):
        await refresh("coder")
        async with signed_in(app) as (http, auth):
            review = await http.post("/api/services/coder/review", headers=auth,
                                     json={"version": 1, "evidence": "Agreement 7.2 caps retention at 14 days for us."})
            assert review.status_code == 200
        # The provider replaces the reviewed unclear sentence with a different unclear sentence.
        policies["coder"] = UNCLEAR_B
        await refresh("coder")
        with db_factory() as db:
            assert db.get(Service, "coder").current_version == 2
        queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(queue)
    # Nobody has read version 2's new wording, so confidential work should wait.
    # (Asserted outside the lifespan so the failure is not wrapped in an ExceptionGroup.)
    assert statuses(db_factory)["c1"][0] == "WAITING_POLICY", statuses(db_factory)["c1"]


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="EDGE-17: review accepts evidence that is only whitespace")
async def test_review_needs_real_evidence(harness):
    build, policies, _ = harness
    policies["coder"] = TRAINING
    app = build(auto_authorize=False)
    async with app.router.lifespan_context(app):
        await app.state.refresh("coder")
        async with signed_in(app) as (http, auth):
            blank = await http.post("/api/services/coder/review", headers=auth, json={"version": 1, "evidence": " " * 12})
    assert blank.status_code == 422


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="EDGE-18: identical text at a different final URL creates a new version on every read")
async def test_same_text_from_alternating_urls_is_not_a_new_version(tmp_path):
    url = f"sqlite:///{(tmp_path / 'ws.db').as_posix()}"
    config = Config("alembic.ini")
    config.attributes["database_url"] = url
    command.upgrade(config, "head")
    reads = iter(range(100))

    async def fetch(target, hosts, fixture_ca=""):
        # A CDN or locale redirect that alternates between two addresses for the same page.
        return f"{target}?{'en-gb' if next(reads) % 2 else 'en-us'}", SAFE

    settings = LiveSettings(url, ADMIN, MCP, frozenset({"policy.example"}), workspace="sandbox", actor_tokens=TOKENS)
    app = create_app(settings, registry_for(tmp_path), fetch=fetch, schedule=False)
    async with app.router.lifespan_context(app):
        for _ in range(4):
            await app.state.refresh("coder")
    with sessions(url)() as db:
        versions = db.scalar(select(func.count()).select_from(Version).where(Version.service_id == "coder"))
    assert versions == 1, f"{versions} versions of one unchanged text"


async def test_review_of_a_version_that_is_no_longer_current_is_refused(harness):
    build, policies, db_factory = harness
    policies["coder"] = TRAINING
    app = build(auto_authorize=False)
    async with app.router.lifespan_context(app):
        await app.state.refresh("coder")
        policies["coder"] = RETENTION_365
        await app.state.refresh("coder")
        async with signed_in(app) as (http, auth):
            stale = await http.post("/api/services/coder/review", headers=auth,
                                    json={"version": 1, "evidence": "Reviewed version 1 against our agreement."})
        assert stale.status_code == 409
        with db_factory() as db:
            assert db.get(Service, "coder").status == "REVIEW_REQUIRED"


async def test_two_changes_in_a_row_then_revert(harness):
    build, policies, db_factory = harness
    app = build()
    queue, refresh = app.state.queue, app.state.refresh
    async with app.router.lifespan_context(app):
        await refresh("coder")
        policies["coder"] = TRAINING
        await refresh("coder")
        queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(queue)
        assert statuses(db_factory)["c1"] == ("WAITING_POLICY", "TRAINING_ALLOWED")
        policies["coder"] = RETENTION_365
        await refresh("coder")
        queue.reconcile_waiting()
        assert statuses(db_factory)["c1"] == ("WAITING_POLICY", "TRAINING_ALLOWED")
        with db_factory() as db:
            assert db.scalar(select(Task).where(Task.client_task_id == "c1")).policy_version == 3
        policies["coder"] = SAFE                      # back to the original text
        await refresh("coder")
        await drain(queue)
        assert statuses(db_factory)["c1"][0] == "DELIVERED"
        with db_factory() as db:
            assert db.get(Service, "coder").current_version == 4   # a revert is a new version that carries approval
