"""Edge cases for the Policy Sandbox website (policy_site/), read back the way Privora reads it."""
import importlib
from contextlib import asynccontextmanager

import httpx
import pytest

from tests.test_policy_site import fetch, outcome

PASSCODE = "judge-passcode-for-tests"


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setenv("POLICY_SITE_DB", str(tmp_path / "site.db"))
    monkeypatch.setenv("POLICY_SITE_PASSCODE", PASSCODE)
    module = importlib.reload(importlib.import_module("policy_site.app"))
    module.init()
    return module


@asynccontextmanager
async def editor(site):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=site.app), base_url="https://policies.example") as http:
        assert (await http.post("/login", data={"passcode": PASSCODE, "next": "/edit/codepilot"})).status_code == 303
        yield http


async def test_empty_and_oversized_terms_are_refused(site):
    async with editor(site) as http:
        for content in ("", " " * 500, "\n" * 80, "x" * 38, "x" * 60_001):
            response = await http.post("/edit/codepilot/publish", data={"content": content})
            assert response.status_code == 422, len(content)
        assert (await http.post("/edit/codepilot/publish", data={"content": "x" * 59_999})).status_code == 303
    assert site.current("codepilot")["number"] == 2


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="EDGE-28: length limits are off by one (39 characters accepted, exactly 60,000 refused)")
async def test_length_limits_match_the_message(site):
    async with editor(site) as http:
        too_short = await http.post("/edit/codepilot/publish", data={"content": "x" * 39})
        longest = await http.post("/edit/codepilot/publish", data={"content": "x" * 60_000})
    assert (too_short.status_code, longest.status_code) == (422, 303)


async def test_html_in_terms_is_shown_as_text(site):
    hostile = ('We do not use customer content to train our models. <script>alert("x")</script> '
               '<img src=x onerror=alert(1)> **<b>bold</b>** </textarea><script>alert(2)</script>')
    async with editor(site) as http:
        assert (await http.post("/edit/codepilot/publish", data={"content": hostile, "note": "<i>note</i>"})).status_code == 303
        pages = [(await http.get(path)).text for path in ("/p/codepilot/privacy", "/p/codepilot/history", "/edit/codepilot")]
    for page in pages:
        assert '<script>alert("x")' not in page and "<img src=x" not in page and "<script>alert(2)" not in page
        assert "<b>bold</b>" not in page and "<i>note</i>" not in page
    assert "&lt;script&gt;" in pages[0]
    # Privora reads the tags as plain words, not markup.
    assert "<script>" in await fetch(site.app, "/p/codepilot/privacy")


async def test_revert_restores_the_original_terms(site):
    original = site.baseline("codepilot")
    async with editor(site) as http:
        await http.post("/edit/codepilot/publish", data={"content": original + "\nWe retain customer content for 365 days.\n"})
        assert outcome(await fetch(site.app, "/p/codepilot/privacy"))["retention"] == "FAIL"
        assert (await http.post("/edit/codepilot/revert")).status_code == 303
    assert site.current("codepilot")["content"] == original
    assert set(outcome(await fetch(site.app, "/p/codepilot/privacy")).values()) == {"PASS"}


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="EDGE-11: a bullet without a full stop, published on the site, is not read by Privora")
async def test_a_bullet_point_published_on_the_site_is_read(site):
    async with editor(site) as http:
        content = site.baseline("codepilot") + "\n- we may use customer content to train our models\n"
        assert (await http.post("/edit/codepilot/publish", data={"content": content})).status_code == 303
    assert outcome(await fetch(site.app, "/p/codepilot/privacy"))["training"] != "PASS"


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="EDGE-27: '#### Heading' is not a heading on the site, so the hashes become part of a policy sentence")
async def test_level_four_headings_render_as_headings(site):
    async with editor(site) as http:
        content = site.baseline("codepilot") + "\n#### Model training\n"
        await http.post("/edit/codepilot/publish", data={"content": content})
        page = (await http.get("/p/codepilot/privacy")).text
    assert "####" not in page
