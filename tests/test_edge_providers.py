"""Edge cases for adding providers from the dashboard (Production, POST /api/providers)."""
from contextlib import asynccontextmanager

import httpx
import pytest
from alembic import command
from alembic.config import Config

from privora.app import MAX_ADDED_PROVIDERS, create_app
from privora.live_config import LiveSettings
from tests.test_workspace import ADMIN, MCP, SAFE, TOKENS, registry_for

TERMS = "Acme will not use Customer Content to train its models. We retain prompts for 30 days."


@asynccontextmanager
async def production(tmp_path):
    url = f"sqlite:///{(tmp_path / 'ws.db').as_posix()}"
    config = Config("alembic.ini")
    config.attributes["database_url"] = url
    command.upgrade(config, "head")

    async def fetch(target, hosts, fixture_ca=""):
        return target, SAFE if "/p/" in target else TERMS

    registry = registry_for(tmp_path)
    registry.workspace.environment = "production"
    settings = LiveSettings(url, ADMIN, MCP, frozenset({"policy.example"}), workspace="sandbox", actor_tokens=TOKENS)
    app = create_app(settings, registry, fetch=fetch, schedule=False)
    async with app.router.lifespan_context(app), \
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as http:
        headers = {"X-Privora-Live": "1"}
        await http.post("/api/session", json={"secret": ADMIN}, headers=headers)
        auth = headers | {"Cookie": "privora_session=" + http.cookies.get("privora_session", path="/api/ws/sandbox")}

        async def add(address, name=""):
            return await http.post("/api/providers", headers=auth, json={"address": address, "name": name})
        yield http, auth, add


@pytest.mark.parametrize("variant", [
    pytest.param("https://acme.example/terms/", id="trailing-slash"),
    pytest.param("https://acme.example/terms?utm_source=newsletter", id="query"),
    pytest.param("https://www.acme.example/terms", id="www"),
])
@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="EDGE-24: the same page added with a trailing slash, query string or www. becomes a second provider")
async def test_the_same_page_cannot_be_added_twice(tmp_path, variant):
    async with production(tmp_path) as (_, _, add):
        assert (await add("https://acme.example/terms", "Acme")).status_code == 200
        second = await add(variant, "Acme again")
    assert second.status_code == 409, second.json()


async def test_the_same_address_in_other_spellings_is_refused(tmp_path):
    async with production(tmp_path) as (_, _, add):
        assert (await add("https://acme.example/terms", "Acme")).status_code == 200
        for same in ("https://ACME.example/terms", "acme.example/terms", "https://acme.example/terms#section-2"):
            assert (await add(same, "Acme")).status_code == 409, same


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="EDGE-25: a name with no ASCII letters gets a meaningless id ('provider', 'b-cher')")
async def test_non_ascii_names_get_a_recognisable_id(tmp_path):
    async with production(tmp_path) as (_, _, add):
        first = (await add("https://hin.example/terms", "डेटा")).json()
        second = (await add("https://buecher.example/terms", "Bücher")).json()
    assert first["id"] not in {"provider", "provider-2"} and second["id"] != "b-cher", (first["id"], second["id"])


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="EDGE-26: a removed provider can still be reviewed and approved")
async def test_a_removed_provider_cannot_be_approved(tmp_path):
    async with production(tmp_path) as (http, auth, add):
        added = (await add("https://acme.example/terms", "Acme")).json()
        assert (await http.delete(f"/api/providers/{added['id']}", headers=auth)).status_code == 200
        review = await http.post(f"/api/services/{added['id']}/review", headers=auth,
                                 json={"version": 1, "evidence": "Approving a provider nobody watches."})
    assert review.status_code in {404, 409}, review.json()


async def test_long_names_many_providers_and_re_adding(tmp_path):
    async with production(tmp_path) as (http, auth, add):
        assert (await add("https://long.example/terms", "N" * 61)).status_code == 422
        first, second = (await add("https://long.example/terms", "N" * 60)).json(), (await add("https://long.example/other", "N" * 60)).json()
        assert first["id"] == "n" * 40 and second["id"] == "n" * 40 + "-2"
        for number in range(MAX_ADDED_PROVIDERS - 2):
            assert (await add(f"https://site{number}.example/terms", f"Site {number}")).status_code == 200
        assert (await add("https://one-too-many.example/terms", "Too many")).status_code == 429
        assert (await http.delete(f"/api/providers/{first['id']}", headers=auth)).status_code == 200
        again = (await add("https://long.example/terms", "Renamed")).json()
        assert again["id"] == first["id"] and again["version"] == 1      # history resumed
