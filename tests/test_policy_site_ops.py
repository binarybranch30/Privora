"""Policy Sandbox site operations: surviving restarts, baseline re-seeding, reset between judges, the QR page,
and the proposed per-judge sessions (off by default)."""
import importlib
import re
import sqlite3
import xml.etree.ElementTree as ET

import httpx
import pytest

from policy_site import qr
from privora.claims import extract_claims
from tests.test_policy_site import fetch, outcome

PASSCODE = "judge-passcode-for-tests"
TRAINING = "\nWe may use customer content to train and improve our AI models.\n"


@pytest.fixture
def make_site(tmp_path, monkeypatch):
    def make(**env):
        settings = {"POLICY_SITE_DB": str(tmp_path / "data" / "site.db"), "POLICY_SITE_PASSCODE": PASSCODE,
                    "POLICY_SITE_JUDGE_SESSIONS": "0"} | env  # plain editor unless a test asks; None = unset
        for name in ("POLICY_SITE_RESET_PASSCODE", "POLICY_SITE_JUDGE_SESSIONS", "POLICY_SITE_PUBLIC_URL", "POLICY_SITE_JUDGE_SESSION_HOURS",
                     "POLICY_SITE_BEHIND_PROXY", "POLICY_SITE_PROXY_HOPS"):
            monkeypatch.delenv(name, raising=False)
        for name, value in settings.items():
            if value is not None:
                monkeypatch.setenv(name, value)
        module = importlib.reload(importlib.import_module("policy_site.app"))
        module.init()
        return module
    return make


def client(site):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=site.app), base_url="https://policies.example")


async def signed_in(site, label=""):
    http = client(site)
    response = await http.post("/login", data={"passcode": PASSCODE, "next": "/edit/codepilot", "label": label})
    assert response.status_code == 303
    return http


# ------------------------------------------------------------------ restarts and redeploys
async def test_edits_and_sign_ins_survive_a_restart(make_site, tmp_path):
    site = make_site()
    assert (tmp_path / "data" / "site.db").exists()   # the folder is created, as on a fresh persistent disk
    http = await signed_in(site)
    edited = site.baseline("codepilot") + TRAINING
    assert (await http.post("/edit/codepilot/publish", data={"content": edited})).status_code == 303

    restarted = make_site()   # a new process: module state is gone, the database file stays
    assert restarted.current("codepilot")["content"] == edited and restarted.current("codepilot")["number"] == 2
    assert outcome(await fetch(restarted.app, "/p/codepilot/privacy"))["training"] == "FAIL"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=restarted.app), base_url="https://policies.example",
                                 cookies=http.cookies) as again:
        assert (await again.post("/edit/codepilot/publish", data={"content": edited + "More.\n"})).status_code == 303
    await http.aclose()


def test_a_new_baseline_replaces_only_untouched_terms(make_site, monkeypatch, tmp_path):
    site = make_site()
    with sqlite3.connect(tmp_path / "data" / "site.db") as connection:
        connection.execute("INSERT INTO revisions (slug, number, content, note, author, published_at) VALUES "
                           "('docmind', 2, 'A tester edit that must survive the redeploy.', '', 'tester', '2026-12-01T00:00:00+00:00')")

    baselines = tmp_path / "baselines"
    baselines.mkdir()
    for slug in site.PROVIDERS:
        (baselines / f"{slug}.md").write_text(site.baseline(slug) + "\nEditorial update.\n", encoding="utf-8")
    site = make_site()   # reload before patching, then run init again with the new files
    monkeypatch.setattr(site, "BASELINES", baselines)
    with sqlite3.connect(tmp_path / "data" / "site.db") as connection:
        connection.execute("DELETE FROM revisions WHERE slug = 'voiceforge'")   # as if the redeploy added this service
    with site.transaction() as connection:
        actions = site.seed_baselines(connection)
    assert actions["docmind"] == "kept" and site.current("docmind")["number"] == 2
    assert actions["codepilot"] == "updated to the new baseline"
    assert site.current("codepilot")["content"].endswith("Editorial update.\n") and site.current("codepilot")["number"] == 2
    assert actions["voiceforge"] == "seeded" and site.current("voiceforge")["number"] == 1
    with site.transaction() as connection:
        assert set(site.seed_baselines(connection).values()) == {"kept"}   # running it again changes nothing


def test_an_older_database_is_upgraded_in_place(tmp_path, make_site):
    path = tmp_path / "data" / "site.db"
    path.parent.mkdir()
    with sqlite3.connect(path) as connection:   # the schema before this change
        connection.execute("""CREATE TABLE revisions (id INTEGER PRIMARY KEY AUTOINCREMENT, slug TEXT NOT NULL, number INTEGER NOT NULL,
            content TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', author TEXT NOT NULL, published_at TEXT NOT NULL, UNIQUE(slug, number))""")
        connection.execute("INSERT INTO revisions (slug, number, content, author, published_at) VALUES "
                           "('codepilot', 1, 'Old terms kept by the old site, long enough to publish.', 'tester', '2026-11-01T00:00:00+00:00')")
    site = make_site()
    assert site.current("codepilot")["content"].startswith("Old terms") and site.current("codepilot")["session_code"] == ""
    assert site.current("financeparse")["author"] == "baseline"


# ------------------------------------------------------------------ reset between judges
async def test_reset_restores_every_baseline_and_keeps_history(make_site):
    site = make_site()
    http = await signed_in(site)
    for slug in ("codepilot", "voiceforge"):
        await http.post(f"/edit/{slug}/publish", data={"content": site.baseline(slug) + TRAINING})
    form = await http.get("/reset")
    assert form.status_code == 200 and 'name="passcode"' in form.text

    assert (await http.post("/api/reset")).status_code == 401
    assert (await http.post("/api/reset", headers={"Authorization": "Bearer wrong"})).status_code == 401
    response = await http.post("/api/reset", headers={"Authorization": f"Bearer {PASSCODE}"})
    assert response.status_code == 200
    body = response.json()
    assert body["changed"] == 2 and body["signed_out"] == 0
    assert {item["slug"] for item in body["services"] if item["changed"]} == {"codepilot", "voiceforge"}
    for slug in site.PROVIDERS:
        assert site.current(slug)["content"] == site.baseline(slug)
        assert set(outcome(await fetch(site.app, f"/p/{slug}/privacy")).values()) == {"PASS"}
    history = [row["author"] for row in site.revisions("codepilot")]
    assert history == ["reset", "tester", "baseline"]   # nothing deleted
    assert (await http.post("/api/reset", headers={"Authorization": f"Bearer {PASSCODE}"})).json()["changed"] == 0
    # Still signed in: the API reset didn't ask to sign testers out.
    assert (await http.post("/edit/codepilot/publish", data={"content": site.baseline("codepilot") + TRAINING})).status_code == 303
    await http.aclose()


async def test_reset_button_can_sign_every_tester_out(make_site):
    site = make_site(POLICY_SITE_RESET_PASSCODE="operator-only-reset-code")
    tester = await signed_in(site)
    async with client(site) as operator:
        assert (await operator.post("/reset", data={"passcode": PASSCODE, "sign_out": "1"})).status_code == 401   # the editor passcode isn't enough
        page = await operator.post("/reset", data={"passcode": "operator-only-reset-code", "sign_out": "1"})
        assert page.status_code == 200 and "tester session(s) ended" in page.text
    assert (await tester.post("/edit/codepilot/publish", data={"content": "x" * 50})).status_code == 401
    await tester.aclose()


async def test_reset_without_a_passcode_is_disabled(make_site):
    site = make_site(POLICY_SITE_PASSCODE="")
    async with client(site) as http:
        assert (await http.post("/api/reset", headers={"Authorization": "Bearer "})).status_code == 503


async def test_wrong_passcodes_are_limited_per_client(make_site):
    site = make_site()
    async with client(site) as http:
        for _ in range(site.FAILED_LIMIT):
            assert (await http.post("/login", data={"passcode": "guess"})).status_code == 401
        assert (await http.post("/login", data={"passcode": PASSCODE})).status_code == 429   # even the right one, for now
        # Reset has its own counter: guessing the editor passcode doesn't lock the operator out of reset.
        assert (await http.post("/api/reset", headers={"Authorization": f"Bearer {PASSCODE}"})).status_code == 200
        for _ in range(site.FAILED_LIMIT):
            assert (await http.post("/api/reset", headers={"Authorization": "Bearer guess"})).status_code == 401
        assert (await http.post("/api/reset", headers={"Authorization": f"Bearer {PASSCODE}"})).status_code == 429
        assert (await http.post("/reset", data={"passcode": PASSCODE})).status_code == 429   # page and API share the reset counter


def proxied(site, visitor):
    """A client whose requests arrive through Render's proxy, which appends the visitor's address."""
    transport = httpx.ASGITransport(app=site.app, client=("10.0.0.7", 443))   # every request comes from the proxy
    return httpx.AsyncClient(transport=transport, base_url="http://policies.example",
                             headers={"x-forwarded-for": visitor, "x-forwarded-proto": "https"})


async def test_behind_a_proxy_one_visitor_cannot_lock_out_another(make_site):
    site = make_site(POLICY_SITE_BEHIND_PROXY="1")
    # The attacker also writes a fake left-most entry; only the proxy's own (right-most) entry counts.
    async with proxied(site, "1.2.3.4, 203.0.113.9") as attacker, proxied(site, "198.51.100.20") as judge:
        for _ in range(site.FAILED_LIMIT):
            assert (await attacker.post("/login", data={"passcode": "guess"})).status_code == 401
            assert (await attacker.post("/api/reset", headers={"Authorization": "Bearer guess"})).status_code == 401
        assert (await attacker.post("/login", data={"passcode": PASSCODE})).status_code == 429
        assert (await judge.post("/login", data={"passcode": PASSCODE})).status_code == 303
        assert (await judge.post("/api/reset", headers={"Authorization": f"Bearer {PASSCODE}"})).status_code == 200
    # Changing the forged left-most part doesn't give the attacker a fresh counter.
    async with proxied(site, "9.9.9.9, 203.0.113.9") as same_attacker:
        assert (await same_attacker.post("/login", data={"passcode": PASSCODE})).status_code == 429


async def test_without_proxy_mode_forwarded_addresses_are_ignored(make_site):
    site = make_site()
    async with client(site) as http:
        for number in range(site.FAILED_LIMIT):
            headers = {"x-forwarded-for": f"203.0.113.{number}"}   # a different claimed address every time
            assert (await http.post("/login", data={"passcode": "guess"}, headers=headers)).status_code == 401
        assert (await http.post("/login", data={"passcode": PASSCODE}, headers={"x-forwarded-for": "198.51.100.1"})).status_code == 429


def test_proxy_hops_and_bad_headers(make_site):
    from starlette.requests import Request

    def request(forwarded, host="10.0.0.7"):
        headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded is not None else []
        return Request({"type": "http", "headers": headers, "client": (host, 1)})

    site = make_site(POLICY_SITE_BEHIND_PROXY="1", POLICY_SITE_PROXY_HOPS="2")
    assert site.client_key(request("1.1.1.1, 203.0.113.9, 172.16.0.2")) == "203.0.113.9"
    assert site.client_key(request("203.0.113.9")) == "10.0.0.7"          # fewer entries than trusted hops
    assert site.client_key(request("not-an-ip, 172.16.0.2")) == "10.0.0.7"
    assert site.client_key(request(None)) == "10.0.0.7"
    assert make_site().client_key(request("203.0.113.9")) == "10.0.0.7"  # proxy mode off


def test_failure_tracking_stays_bounded(make_site, monkeypatch):
    from starlette.requests import Request

    site = make_site()
    monkeypatch.setattr(site, "MAX_TRACKED", 50)
    for number in range(200):
        with pytest.raises(Exception):
            site.check_passcode(Request({"type": "http", "headers": [], "client": (f"203.0.113.{number}", 1)}), "guess", PASSCODE, "login")
    assert len(site._failures) <= 51


async def test_editor_cookie_is_secure_behind_the_proxy(make_site):
    site = make_site(POLICY_SITE_BEHIND_PROXY="1")
    async with proxied(site, "198.51.100.20") as judge:   # plain HTTP between the proxy and the site
        response = await judge.post("/login", data={"passcode": PASSCODE})
        assert "secure" in response.headers["set-cookie"].lower()
    plain = make_site()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=plain.app), base_url="http://127.0.0.1:8450") as local:
        assert "secure" not in (await local.post("/login", data={"passcode": PASSCODE})).headers["set-cookie"].lower()
    public = make_site(POLICY_SITE_PUBLIC_URL="https://sandbox.example.org")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=public.app), base_url="http://127.0.0.1:8450") as http:
        assert "secure" in (await http.post("/login", data={"passcode": PASSCODE})).headers["set-cookie"].lower()


async def test_status_api_says_what_is_live(make_site):
    site = make_site()
    http = await signed_in(site)
    await http.post("/edit/codepilot/publish", data={"content": site.baseline("codepilot") + TRAINING, "note": "judge edit"})
    status = (await http.get("/api/status")).json()
    assert status["judge_sessions"] is False and len(status["services"]) == len(site.PROVIDERS)
    codepilot = next(item for item in status["services"] if item["slug"] == "codepilot")
    assert codepilot["baseline"] is False and codepilot["current"]["number"] == 2 and codepilot["current"]["note"] == "judge edit"
    assert codepilot["current"]["session_code"] is None and len(codepilot["current"]["sha256"]) == 64
    listed = (await http.get("/api/revisions/codepilot")).json()
    assert [item["number"] for item in listed["revisions"]] == [2, 1]
    assert (await http.get("/api/revisions/nope")).status_code == 404
    await http.aclose()


# ------------------------------------------------------------------ QR code
def format_bits(modules):
    """Read both copies of the format information and undo the mask, as a scanner does."""
    size = len(modules)
    bit = lambda x, y: int(modules[y][x])   # noqa: E731
    first = [bit(8, i) for i in range(6)] + [bit(8, 7), bit(8, 8), bit(7, 8)] + [bit(14 - i, 8) for i in range(9, 15)]
    second = [bit(size - 1 - i, 8) for i in range(8)] + [bit(8, size - 15 + i) for i in range(8, 15)]
    value = sum(b << i for i, b in enumerate(first))
    return value ^ 0x5412, sum(b << i for i, b in enumerate(second)) ^ 0x5412


def bch_valid(word):
    remainder = word
    for shift in range(4, -1, -1):
        if remainder >> (shift + 10) & 1:
            remainder ^= 0x537 << shift
    return remainder == 0


@pytest.mark.parametrize("text", ["https://127.0.0.1:8450/", "https://privora-policy-sandbox.onrender.com/p/codepilot/privacy",
                                  "https://example.org/" + "a" * 150])
def test_qr_codes_have_valid_structure(text):
    modules = qr.encode(text)
    size = len(modules)
    version = (size - 17) // 4
    assert size == version * 4 + 17 and 1 <= version <= 10
    for x0, y0 in ((0, 0), (size - 7, 0), (0, size - 7)):   # finder patterns
        for dy in range(7):
            for dx in range(7):
                ring = max(abs(dx - 3), abs(dy - 3))
                assert modules[y0 + dy][x0 + dx] == (ring != 2)
    assert all(modules[6][i] == (i % 2 == 0) for i in range(8, size - 8))   # timing pattern
    assert modules[size - 8][8]   # dark module
    first, second = format_bits(modules)
    assert first == second and bch_valid(first) and first >> 13 == 0b00   # level M, error-correction bits check out
    if version >= 7:
        bits = sum(int(modules[i // 3][size - 11 + i % 3]) << i for i in range(18))
        assert bits >> 12 == version


def test_qr_refuses_text_that_does_not_fit():
    with pytest.raises(qr.QRError):
        qr.encode("x" * 300)


async def test_qr_page_shows_the_site_address(make_site):
    site = make_site()
    async with client(site) as http:
        page = await http.get("/qr")
        assert page.status_code == 200 and "https://policies.example/" in page.text and "<svg" in page.text
        image = await http.get("/qr.svg?target=/p/voiceforge/privacy")
        assert image.headers["content-type"] == "image/svg+xml"
        root = ET.fromstring(image.text)
        assert root.tag.endswith("svg") and "https://policies.example/p/voiceforge/privacy" in root.findtext("{http://www.w3.org/2000/svg}title")
        for bad in ("https://evil.example/", "//evil.example", "/p/unknown/privacy", "/p/codepilot/privacy?x=1", "/reset"):
            assert (await http.get("/qr.svg", params={"target": bad})).status_code == 404, bad
        forwarded = await http.get("/qr", headers={"x-forwarded-proto": "https", "host": "sandbox.example.org"})
        assert "https://sandbox.example.org/" in forwarded.text
        assert (await http.get("/qr", headers={"host": "bad host<script>"})).status_code == 400
    configured = make_site(POLICY_SITE_PUBLIC_URL="https://privora-policy-sandbox.onrender.com/")
    async with client(configured) as http:
        assert "https://privora-policy-sandbox.onrender.com/" in (await http.get("/qr")).text


# ------------------------------------------------------------------ per-judge sessions (proposed, off by default)
async def test_judge_sessions_are_on_by_default(make_site):
    site = make_site(POLICY_SITE_JUDGE_SESSIONS=None)   # approved 2026-12-02: on unless set to 0
    http = await signed_in(site, label="Judge Ada")
    assert 'name="base"' in (await http.get("/edit/codepilot")).text
    assert (await http.post("/edit/codepilot/publish", data={"content": site.baseline("codepilot") + TRAINING})).status_code == 409
    await http.aclose()


async def test_judge_sessions_off_when_set_to_0(make_site):
    site = make_site(POLICY_SITE_JUDGE_SESSIONS="0")
    http = await signed_in(site, label="Judge Ada")
    await http.post("/edit/codepilot/publish", data={"content": site.baseline("codepilot") + TRAINING})
    assert site.current("codepilot")["session_code"] == "" and site.current("codepilot")["author"] == "tester"
    assert "judge session" not in (await http.get("/p/codepilot/privacy")).text
    assert 'name="base"' not in (await http.get("/edit/codepilot")).text
    await http.aclose()


async def test_judge_sessions_tag_edits_and_privora_reads_whose_edit_it_was(make_site):
    site = make_site(POLICY_SITE_JUDGE_SESSIONS="1")
    ada = await signed_in(site, label="Ada <script>alert(1)</script> & co")
    editor = (await ada.get("/edit/codepilot")).text
    code = re.search(r"You are <strong>(J-[A-Z2-9]{4})</strong>", editor).group(1)
    assert not set(code[2:]) & set("IO01")
    base = re.search(r'name="base" value="(\d+)"', editor).group(1)
    assert (await ada.post("/edit/codepilot/publish", data={"content": site.baseline("codepilot") + TRAINING, "base": base})).status_code == 303
    row = site.current("codepilot")
    assert (row["session_code"], row["author"]) == (code, "judge")
    assert row["session_label"] == "Ada scriptalert1script co"[:24]

    page = (await ada.get("/p/codepilot/privacy")).text
    assert "<script>alert" not in page
    text = await fetch(site.app, "/p/codepilot/privacy")
    # Privora's own reading of the page names the session, and the attribution adds no claim.
    assert text.splitlines()[-1] == f"Published by judge session {code}."
    assert not extract_claims(text.splitlines()[-1]) and outcome(text)["training"] == "FAIL"
    assert "Ada" not in text   # the judge's own label never reaches the text Privora reads
    status = (await ada.get("/api/status")).json()
    assert status["judge_sessions"] is True
    assert next(s for s in status["services"] if s["slug"] == "codepilot")["current"]["session_code"] == code
    await ada.aclose()


async def test_two_judges_cannot_overwrite_each_other_silently(make_site):
    site = make_site(POLICY_SITE_JUDGE_SESSIONS="1")
    ada, bo = await signed_in(site, "Ada"), await signed_in(site, "Bo")
    base = re.search(r'name="base" value="(\d+)"', (await ada.get("/edit/docmind")).text).group(1)
    assert re.search(r'name="base" value="(\d+)"', (await bo.get("/edit/docmind")).text).group(1) == base

    assert (await ada.post("/edit/docmind/publish", data={"content": site.baseline("docmind") + TRAINING, "base": base})).status_code == 303
    mine = site.baseline("docmind") + "\nWe retain customer content for 365 days.\n"
    refused = await bo.post("/edit/docmind/publish", data={"content": mine, "base": base})
    assert refused.status_code == 409
    assert "Not published" in refused.text and "Ada" in refused.text
    assert "We retain customer content for 365 days." in refused.text   # Bo's text is kept for another try
    assert site.current("docmind")["content"].endswith(TRAINING.lstrip("\n"))   # Ada's edit is still live
    newer = re.search(r'name="base" value="(\d+)"', refused.text).group(1)
    assert int(newer) == int(base) + 1
    assert (await bo.post("/edit/docmind/revert", data={"base": base})).status_code == 409
    assert (await bo.post("/edit/docmind/publish", data={"content": mine})).status_code == 409   # no base: never a blind overwrite
    assert (await bo.post("/edit/docmind/publish", data={"content": mine, "base": newer})).status_code == 303
    assert site.current("docmind")["session_label"] == "Bo"
    await ada.aclose()
    await bo.aclose()


async def test_judge_sessions_are_short_lived_and_can_be_ended(make_site, tmp_path):
    site = make_site(POLICY_SITE_JUDGE_SESSIONS="1", POLICY_SITE_JUDGE_SESSION_HOURS="0.5")
    http = await signed_in(site)
    response = await http.post("/login", data={"passcode": PASSCODE, "next": "/edit/codepilot"})
    assert "Max-Age=1800" in response.headers["set-cookie"]
    with sqlite3.connect(tmp_path / "data" / "site.db") as connection:
        connection.execute("UPDATE editor_sessions SET expires_at = 0")
    assert "Sign in to edit" in (await http.get("/edit/codepilot")).text
    http = await signed_in(site)
    assert (await http.post("/logout")).status_code == 303
    http.cookies.clear()
    assert "Sign in to edit" in (await http.get("/edit/codepilot")).text
    await http.aclose()
