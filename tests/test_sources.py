"""Policy retrieval, archive import and GitHub connector boundaries."""
import io
import shutil
import subprocess
import zipfile
from contextlib import asynccontextmanager
from threading import Thread
from types import SimpleNamespace

import httpx
import pytest
from alembic import command
from alembic.config import Config

from privora import live_connector
from privora.db import Service, sessions
from privora.live_archive import import_archive
from privora.live_config import LiveSettings
from privora.live_connector import github_text
from privora.live_fetch import FetchError, fetch_live_policy, fixture_url
from scripts.serve_policy_fixture import fixture_server

URL = "https://policy.example/privacy"
ADMIN = "local-test-admin-secret-not-real"
AGENT = "local-test-mcp-secret-not-real-x"


async def test_fetch_policy_uses_pinned_ip_and_robots():
    state = {"response": "<main><p>We retain account records for thirty days.</p></main>"}
    seen = []

    async def resolve(host):
        assert host == "policy.example"
        return "93.184.216.34"

    def handler(request):
        assert request.url.host == "93.184.216.34"
        assert request.headers["host"] == "policy.example"
        assert request.extensions["sni_hostname"] == "policy.example"
        seen.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=state.get("robots", "User-agent: *\nAllow: /"))
        if state.get("redirect"):
            return httpx.Response(302, headers={"Location": state["redirect"]})
        return httpx.Response(200, html=state["response"])

    async def fetch():
        return await fetch_live_policy(URL, {"policy.example"}, transport=httpx.MockTransport(handler), resolve=resolve)

    assert await fetch() == (URL, "We retain account records for thirty days.")
    assert seen == ["/robots.txt", "/privacy"]
    state["robots"] = "User-agent: *\nDisallow: /privacy"
    with pytest.raises(FetchError, match="ROBOTS_DENIED"):
        await fetch()
    state.pop("robots")
    state["redirect"] = "https://127.0.0.1/private"
    with pytest.raises(FetchError, match="URL_NOT_ALLOWLISTED"):
        await fetch()
    state.pop("redirect")
    state["response"] = "<main></main>"
    with pytest.raises(FetchError, match="MALFORMED_POLICY"):
        await fetch()


def test_fixture_urls_are_loopback_policy_paths_only():
    assert fixture_url("https://127.0.0.1:8450/p/codepilot/privacy")
    assert fixture_url("https://127.0.0.1:8443/privacy")
    for bad in ("https://127.0.0.1:8450/admin", "https://10.0.0.1:8450/privacy", "http://127.0.0.1:8450/privacy",
                "https://127.0.0.1:8450/p/Bad_Slug/privacy", "https://127.0.0.1/privacy"):
        with pytest.raises(FetchError):
            fixture_url(bad)


async def test_trusted_loopback_fixture(tmp_path):
    openssl = shutil.which("openssl")
    if not openssl:
        pytest.skip("OpenSSL is needed to generate development TLS credentials")
    cert, key, state = (tmp_path / name for name in ("fixture.crt", "fixture.key", "version.txt"))
    subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=Privora Local Fixture",
                    "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", str(key), "-out", str(cert)],
                   check=True, capture_output=True, timeout=15)
    state.write_text("1", encoding="ascii")
    with fixture_server(cert, key, state, 0) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            url = f"https://127.0.0.1:{server.server_port}/privacy"
            final, text = await fetch_live_policy(url, set(), fixture_ca=str(cert))
            assert final == url and "training" in text
        finally:
            server.shutdown()
            worker.join()


def test_archive_import_is_idempotent(tmp_path):
    url = f"sqlite:///{(tmp_path / 'a.db').as_posix()}"
    config = Config("alembic.ini")
    config.attributes["database_url"] = url
    command.upgrade(config, "head")
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as dataset:
        dataset.writestr("GitHub/Privacy Policy/2024-02-03T12-00-00Z.md", "Historical policy evidence.")
    with sessions(url).begin() as db:
        db.add(Service(id="github", name="GitHub", source=URL))
        db.flush()
        release = "https://github.com/OpenTermsArchive/france-versions/releases/tag/sample-2024"
        assert import_archive(db, db.get(Service, "github"), archive, release, "GitHub", "Privacy Policy", URL) == 1
        assert import_archive(db, db.get(Service, "github"), archive, release, "GitHub", "Privacy Policy", URL) == 0


async def test_github_connector_rejects_wrong_repository_before_start():
    settings = LiveSettings("unused", ADMIN, AGENT, frozenset(), github_command="foo", github_token="fixture", github_repo="org/test")
    with pytest.raises(ValueError, match="unavailable"):
        await github_text(settings, "other/repo", "README.md", "a" * 40)


async def test_github_connector_accepts_only_exact_resource(monkeypatch):
    commit = "a" * 40
    uri = f"repo://org/test/sha/{commit}/contents/README.md"
    result = {"uri": uri}
    settings = LiveSettings("unused", ADMIN, AGENT, frozenset(), github_command="fixture", github_token="fixture", github_repo="org/test")

    @asynccontextmanager
    async def transport(params):
        assert params.command == "fixture"
        assert params.args == ["--read-only", "--tools", "get_file_contents", "stdio"]
        assert set(params.env) == {"GITHUB_PERSONAL_ACCESS_TOKEN"}
        yield None, None

    class Session:
        def __init__(self, *_streams):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

        async def initialize(self):
            pass

        async def call_tool(self, name, args):
            assert name == "get_file_contents"
            assert args == {"owner": "org", "repo": "test", "path": "README.md", "sha": commit}
            return SimpleNamespace(isError=False, content=[
                SimpleNamespace(type="text", text=f"successfully downloaded text file (SHA: {commit})"),
                SimpleNamespace(type="resource", resource=SimpleNamespace(uri=result["uri"], text="Approved text")),
            ])

    monkeypatch.setattr(live_connector, "stdio_client", transport)
    monkeypatch.setattr(live_connector, "ClientSession", Session)
    assert await github_text(settings, "org/test", "README.md", commit) == "Approved text"
    result["uri"] = uri.replace("README.md", "elsewhere/README.md")
    with pytest.raises(ValueError, match="exact registered"):
        await github_text(settings, "org/test", "README.md", commit)


def test_a_hosting_company_can_be_added_but_never_covers_its_customers():
    from privora.live_fetch import SiteScope, registrable_domain

    own = SiteScope(registrable_domain("www.squarespace.com"))
    assert "squarespace.com" in own and "www.squarespace.com" in own
    assert "customer.squarespace.com" not in own
    tenant = SiteScope(registrable_domain("acme.gitbook.io"))
    assert "docs.acme.gitbook.io" in tenant and "other.gitbook.io" not in tenant and "gitbook.io" not in tenant
    assert registrable_domain("docs.cloud.google.com") == "google.com"
    with pytest.raises(FetchError):
        registrable_domain("co.uk")
