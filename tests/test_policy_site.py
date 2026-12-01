import importlib

import httpx
import pytest

from privora.claims import extract_claims, summarize
from privora.engine import requirement_steps
from privora.live_fetch import fetch_live_policy

REQUIREMENT = {"training": ["PROHIBITED", "OPT_IN"], "retention_max_days": 30,
               "sharing": ["NONE", "SERVICE_PROVIDERS_ONLY"], "human_review": ["NONE", "ABUSE_ONLY"]}


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setenv("POLICY_SITE_DB", str(tmp_path / "site.db"))
    monkeypatch.setenv("POLICY_SITE_PASSCODE", "judge-passcode-for-tests")
    monkeypatch.setenv("POLICY_SITE_JUDGE_SESSIONS", "0")  # the plain editor; judge sessions: test_policy_site_ops.py
    module = importlib.reload(importlib.import_module("policy_site.app"))
    module.init()
    return module


async def fetch(app, path):
    """Read the page the way Privora does: HTML in, normalized policy text out."""
    transport = httpx.ASGITransport(app=app)

    async def resolve(_host):
        return "93.184.216.34"

    return (await fetch_live_policy(f"https://policies.example{path}", {"policies.example"},
                                    transport=transport, resolve=resolve))[1]


def outcome(text):
    states = summarize(extract_claims(text))
    return {step.check: step.result for step in requirement_steps(states, REQUIREMENT)}


async def test_publishing_changes_the_public_page_and_privora_reads_it(site):
    baseline = await fetch(site.app, "/p/codepilot/privacy")
    assert set(outcome(baseline).values()) == {"PASS"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=site.app), base_url="https://policies.example") as http:
        assert (await http.post("/edit/codepilot/publish", data={"content": "x" * 50})).status_code == 401
        login = await http.post("/login", data={"passcode": "judge-passcode-for-tests", "next": "/edit/codepilot"})
        assert login.status_code == 303
        edited = site.current("codepilot")["content"] + "\nWe may use customer content to train and improve our AI models.\n"
        assert (await http.post("/edit/codepilot/publish", data={"content": edited, "note": "judge"})).status_code == 303
    changed = await fetch(site.app, "/p/codepilot/privacy")
    assert outcome(changed)["training"] == "FAIL"
    assert site.current("codepilot")["number"] == 2


@pytest.mark.parametrize(("label", "sentence"), [pytest.param(label, text, id=f"{i}") for i, (label, text) in
                                                 enumerate(importlib.import_module("policy_site.app").SUGGESTIONS)])
def test_every_suggestion_changes_the_outcome(site, label, sentence):
    text = site.baseline("docmind") + "\n" + sentence
    results = outcome(text)
    expected = "AMBIGUOUS" if label == "Unclear wording" else "FAIL"
    assert expected in results.values(), (label, results)
