"""I4 vendor-notice inbox: deterministic extraction, sender matching, re-read now, same-domain previews only,
and nothing a notice says can change a claim, an approval, a task or a decision."""
import asyncio
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage

import pytest
from sqlalchemy import func, select

from privora import events
from privora.db import Service, Version
from privora.notices import (ImapPoller, NoticeInput, extract_effective_date, extract_links, parse_email, parse_imap_url,
                             parse_senders, sender_domain)
from tests.integration_support import (CODER_URL, MUTATE, SAFE, TRAINING, drain, running, statuses,
                                       workspace)  # noqa: F401  (fixture)

NEW_TERMS = "https://coder.example/legal/privacy-2027"
RECEIVED = date(2026, 12, 1)
FUTURE = (datetime.now(timezone.utc) + timedelta(days=31)).date()


def long_date(day):
    return f"{day.strftime('%B')} {day.day}, {day.year}"


# ------------------------------------------------------------------ deterministic extraction
@pytest.mark.parametrize("text, expected", [
    ("Our updated Privacy Policy will take effect on January 1, 2027.", date(2027, 1, 1)),
    ("The new terms are effective 1 January 2027 for all customers.", date(2027, 1, 1)),
    ("These changes come into force on 2027-02-15.", date(2027, 2, 15)),
    ("Effective Jan. 3rd, 2027, we will share data with our affiliates.", date(2027, 1, 3)),
    ("Starting 15 March, the updated DPA applies.", date(2027, 3, 15)),          # no year: the next 15 March
    ("From December 20 the new terms will apply.", date(2026, 12, 20)),
    ("Last updated: November 2, 2026. The changes take effect on January 1, 2027.", date(2027, 1, 1)),
    ("Last updated: November 2, 2026.", None),                                    # a publication date is not an effective date
    ("We value your privacy. Read the new terms at our website.", None),
    ("The new terms take effect on February 30, 2027.", None),                     # not a real date
    ("Please reply by January 5, 2027 if you have questions.", None),              # no effective wording
])
def test_effective_dates_are_read_only_from_effective_wording(text, expected):
    found, quote = extract_effective_date(text, RECEIVED)
    assert found == expected
    if expected:
        assert quote and quote in " ".join(text.split())


def test_the_quote_is_the_sentence_alone():
    found, quote = extract_effective_date("Our updated terms take effect on January 1, 2027. https://x.example/terms", RECEIVED)
    assert found == date(2027, 1, 1) and quote == "Our updated terms take effect on January 1, 2027."


def test_strong_wording_wins_over_a_bare_from():
    text = "From November 30, 2026 you can preview the changes. They take effect on January 10, 2027."
    assert extract_effective_date(text, RECEIVED)[0] == date(2027, 1, 10)


def test_links_senders_and_settings_are_parsed_strictly():
    text = "Read https://coder.example/legal/privacy-2027. Or (https://evil.example/terms), http://coder.example/x!"
    html = '<p>See <a href="https://coder.example/legal/dpa">the DPA</a> and https://cdn.example/a.png</p>'
    assert extract_links(text, html) == ["https://coder.example/legal/privacy-2027", "https://evil.example/terms",
                                         "http://coder.example/x", "https://coder.example/legal/dpa", "https://cdn.example/a.png"]
    assert len(extract_links(" ".join(f"https://x.example/{n}" for n in range(80)))) == 50
    assert sender_domain("Coder Legal <legal@Mail.Coder.Example>") == "mail.coder.example"
    assert sender_domain("no-at-sign") is None and sender_domain("a@b") is None
    assert parse_senders("coder=coder.example, coder-mail.example;helpdesk=help.example") == {
        "coder": {"coder.example", "coder-mail.example"}, "helpdesk": {"help.example"}}
    for bad in ("coder", "coder=", "Coder=x.example", "coder=not a domain"):
        with pytest.raises(ValueError):
            parse_senders(bad)
    imap = parse_imap_url("imaps://notices%40corp.example:p%40ss@imap.corp.example:993/Vendor%20Notices")
    assert (imap.host, imap.port, imap.user, imap.password, imap.mailbox) == (
        "imap.corp.example", 993, "notices@corp.example", "p@ss", "Vendor Notices")
    for bad in ("imap://u:p@host/INBOX", "imaps://host/INBOX", "https://u:p@host/"):
        with pytest.raises(ValueError):
            parse_imap_url(bad)
    with pytest.raises(ValueError):
        NoticeInput(sender="not an address", body="x")


# ------------------------------------------------------------------ the inbox, end to end
def notice(**fields):
    base = {"sender": "Coder Legal <legal@coder.example>", "subject": "We're updating our Privacy Policy",
            "body": f"Our new terms take effect on {long_date(FUTURE)}. Read them: {NEW_TERMS} . "
                    "Questions? https://support.attacker.example/privacy-update"}
    return base | fields


async def test_notices_are_off_by_default(workspace):
    build, pages, hooks, db_factory = workspace
    app = build()
    async with running(app) as http:
        assert (await http.post("/api/notices", json=notice(), headers=MUTATE)).status_code == 404
        assert (await http.get("/api/notices/upcoming")).status_code == 404
    assert pages.fetched == []


async def test_a_matched_notice_rereads_now_previews_same_domain_terms_and_never_touches_tasks(workspace):
    build, pages, hooks, db_factory = workspace
    app = build(notices=True, event_hub=True)
    pages.text[NEW_TERMS] = TRAINING
    received = []
    events.subscribe(received.append)
    try:
        async with running(app) as http:
            await app.state.refresh("coder")
            await app.state.refresh("helpdesk")
            with db_factory() as db:
                before = (db.get(Service, "coder").status, db.get(Service, "coder").current_version,
                          db.get(Service, "coder").approved_version, db.scalar(select(func.count()).select_from(Version)))
            pages.fetched.clear()

            response = await http.post("/api/notices", json=notice(), headers=MUTATE)
            assert response.status_code == 200, response.text
            result = response.json()

            # Matched by the sender's registrable domain; effective date and quote read from the text.
            assert result["status"] == "MATCHED" and result["service"] == {"id": "coder", "name": "Coder"}
            assert result["effective_date"] == FUTURE.isoformat() and result["days_until"] == 31
            assert "take effect" in result["effective_quote"]
            # The configured page was read again, now; the same-domain terms page was previewed; nothing else was fetched.
            assert pages.fetched == [CODER_URL, NEW_TERMS]
            assert result["refresh"]["status"] == "OK" and result["refresh"]["changed"] is False
            decisions = {link["url"]: link["decision"] for link in result["links"]}
            assert decisions == {NEW_TERMS: "PREVIEW", "https://support.attacker.example/privacy-update": "REFUSED_OTHER_DOMAIN"}
            preview = result["preview"]
            assert preview["outcome"] == "WOULD_HOLD" and preview["url"] == NEW_TERMS
            assert [item["dimension"] for item in preview["problems"]] == ["training"]
            assert preview["changed"][0]["topic"] == "AI training" and "train" in preview["problems"][0]["quotes"][0]
            assert preview["affected"] == [{"workflow": "ana-review", "name": "Code review", "actor": "ana", "actor_name": "Ana",
                                            "documents": ["Payments code"]}]
            assert result["summary"].startswith(f"From {FUTURE.day} {FUTURE.strftime('%B %Y')}, Coder's new terms would hold Ana's Code review")
            assert "AI training" in result["summary"]

            # The preview changed nothing: no version, no approval, and confidential work still goes through.
            with db_factory() as db:
                after = (db.get(Service, "coder").status, db.get(Service, "coder").current_version,
                         db.get(Service, "coder").approved_version, db.scalar(select(func.count()).select_from(Version)))
            assert after == before
            app.state.queue.submit("ana", "ana-review", "secret-code", "after-notice")
            await drain(app)
            assert statuses(db_factory)["after-notice"][0] == "DELIVERED"

            # The upcoming-change read model.
            upcoming = (await http.get("/api/notices/upcoming")).json()["upcoming"]
            assert len(upcoming) == 1
            item = upcoming[0]
            assert item["service"]["id"] == "coder" and item["effective_date"] == FUTURE.isoformat() and item["days_until"] == 31
            assert item["outcome"] == "WOULD_HOLD" and item["affected"][0]["actor_name"] == "Ana"
            assert item["link"] == "https://privora.example/#/sandbox/services/coder"
            listed = (await http.get("/api/notices")).json()
            assert [row["id"] for row in listed] == [result["id"]]
            detail = (await http.get(f"/api/notices/{result['id']}")).json()
            assert "take effect" in detail["body"]
            assert (await http.get("/api/notices/nope")).status_code == 404
            await app.state.integrations.hub.drain()
    finally:
        events.unsubscribe(received.append)
    published = [item for item in received if item["type"] == "notice.received"]
    assert len(published) == 1
    data = published[0]["data"]
    assert data["service"]["id"] == "coder" and data["preview"] == "WOULD_HOLD" and data["links"] == {"total": 2, "refused": 1}
    assert "attacker" not in str(published[0])


async def test_an_unknown_sender_is_recorded_and_nothing_is_fetched(workspace):
    build, pages, hooks, db_factory = workspace
    app = build(notices=True)
    async with running(app) as http:
        await app.state.refresh("coder")
        pages.fetched.clear()
        result = (await http.post("/api/notices", headers=MUTATE, json=notice(
            sender="news@unrelated.example", body=f"Effective {long_date(FUTURE)}: {NEW_TERMS} https://unrelated.example/privacy"))).json()
        assert result["status"] == "UNMATCHED" and result["service"] is None and result["refresh"] is None
        assert {link["decision"] for link in result["links"]} == {"NOT_READ_UNMATCHED"}
        assert pages.fetched == []
        assert (await http.get("/api/notices/upcoming")).json() == {"upcoming": []}
        assert "matches no watched service" in result["summary"]


async def test_links_on_other_domains_are_never_fetched_even_when_they_look_like_terms(workspace):
    build, pages, hooks, db_factory = workspace
    app = build(notices=True)
    lookalikes = ["https://coder.example.attacker.example/legal/privacy", "https://evilcoder.example/privacy",
                  "https://help.example/privacy-2027", "http://coder.example/legal/privacy-2027",
                  "https://coder.example:8443/legal/privacy-2027", "https://user:pw@coder.example/legal/terms"]
    for link in lookalikes:
        pages.text[link] = TRAINING
    async with running(app) as http:
        await app.state.refresh("coder")
        pages.fetched.clear()
        result = (await http.post("/api/notices", headers=MUTATE,
                                  json=notice(body="New terms take effect soon: " + " ".join(lookalikes)))).json()
    assert pages.fetched == [CODER_URL]                       # only the configured page, re-read
    assert result["preview"] is None
    decisions = [link["decision"] for link in result["links"]]
    assert decisions[:3] == ["REFUSED_OTHER_DOMAIN"] * 3
    assert decisions[3:] == ["REFUSED_NOT_HTTPS"] * 3


async def test_a_preview_that_redirects_off_the_providers_domain_is_discarded(workspace):
    build, pages, hooks, db_factory = workspace
    app = build(notices=True)
    pages.text[NEW_TERMS] = TRAINING
    pages.final[NEW_TERMS] = "https://elsewhere.example/terms"     # a fetcher bug or a race: checked again here
    async with running(app) as http:
        await app.state.refresh("coder")
        result = (await http.post("/api/notices", json=notice(), headers=MUTATE)).json()
    assert result["preview"]["outcome"] == "UNREADABLE" and result["preview"]["status"] == "URL_NOT_ALLOWLISTED"
    assert "could not be read" in result["summary"]


async def test_tokens_duplicates_ambiguity_and_sender_mapping(workspace):
    build, pages, hooks, db_factory = workspace
    app = build(notices=True, automation_tokens=True, notice_senders="helpdesk=helpdesk-mail.example")
    pages.text[NEW_TERMS] = SAFE
    async with running(app) as http:
        await app.state.refresh("coder")
        await app.state.refresh("helpdesk")
        refresher = (await http.post("/api/tokens", json={"name": "n8n gmail", "scopes": ["refresh"]}, headers=MUTATE)).json()["token"]
        reader = (await http.post("/api/tokens", json={"name": "reader", "scopes": ["read"]}, headers=MUTATE)).json()["token"]
        as_token = {"Authorization": f"Bearer {refresher}", "Cookie": ""}
        assert (await http.post("/api/notices", json=notice(), headers={"Authorization": f"Bearer {reader}", "Cookie": ""})).status_code == 403
        assert (await http.post("/api/notices", json=notice(), headers={"Cookie": ""})).status_code == 401

        first = await http.post("/api/notices", json=notice(message_id="<m1@coder.example>"), headers=as_token)
        assert first.status_code == 200 and first.json()["submitted_by"] == "n8n gmail"
        assert first.json()["preview"]["outcome"] == "WOULD_MEET_RULE"
        again = (await http.post("/api/notices", json=notice(message_id="<m1@coder.example>"), headers=as_token)).json()
        assert again["duplicate"] is True and again["id"] == first.json()["id"]

        # A second notice within 30 seconds doesn't make the configured page be read again.
        second = (await http.post("/api/notices", json=notice(message_id="<m2@coder.example>"), headers=as_token)).json()
        assert second["refresh"] == {"status": "SKIPPED_RECENTLY_READ"}

        mapped = (await http.post("/api/notices", headers=as_token, json=notice(
            sender="privacy@helpdesk-mail.example", body=f"The updated terms take effect on {long_date(FUTURE)}."))).json()
        assert mapped["status"] == "MATCHED" and mapped["service"]["id"] == "helpdesk" and mapped["preview"] is None
        assert "no new-terms page" in mapped["summary"]

        uses = (await http.get("/api/tokens/uses")).json()
        assert {(use["token_name"], use["outcome"]) for use in uses} >= {("n8n gmail", "ALLOWED"), ("reader", "REFUSED")}


async def test_two_services_on_one_domain_need_the_email_to_name_one(workspace):
    build, pages, hooks, db_factory = workspace
    app = build(notices=True, notice_senders="coder=shared.example;helpdesk=shared.example")
    async with running(app) as http:
        await app.state.refresh("coder")
        await app.state.refresh("helpdesk")
        pages.fetched.clear()
        vague = (await http.post("/api/notices", headers=MUTATE, json=notice(sender="legal@shared.example", body="Changes soon."))).json()
        assert vague["status"] == "AMBIGUOUS_SENDER" and vague["candidates"] == ["coder", "helpdesk"] and pages.fetched == []
        named = (await http.post("/api/notices", headers=MUTATE, json=notice(
            sender="legal@shared.example", subject="Helpdesk privacy update", body="Changes soon."))).json()
        assert named["status"] == "MATCHED" and named["service"]["id"] == "helpdesk"


async def test_past_effective_dates_are_not_upcoming(workspace):
    build, pages, hooks, db_factory = workspace
    app = build(notices=True)
    async with running(app) as http:
        await app.state.refresh("coder")
        past = (await http.post("/api/notices", headers=MUTATE, json=notice(
            body="The new terms took effect on March 1, 2025.", received_at="2025-02-01T00:00:00Z"))).json()
        assert past["effective_date"] == "2025-03-01" and past["days_until"] < 0
        assert (await http.get("/api/notices/upcoming")).json() == {"upcoming": []}


# ------------------------------------------------------------------ IMAP poller (fake mailbox)
def raw_email(sender, subject, text, html=None, message_id="<x@coder.example>"):
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = sender, "notices@corp.example", subject
    message["Date"], message["Message-ID"] = "Tue, 01 Dec 2026 09:00:00 +0000", message_id
    message.set_content(text)
    if html:
        message.add_alternative(html, subtype="html")
    message.add_attachment(b"%PDF-1.4 synthetic", maintype="application", subtype="pdf", filename="terms.pdf")
    return message.as_bytes()


class FakeImap:
    def __init__(self, mailbox):
        self.mailbox, self.calls = mailbox, []

    def login(self, user, password):
        self.calls.append(("login", user))

    def select(self, name):
        self.calls.append(("select", name))

    def uid(self, command, *args):
        self.calls.append(("uid", command) + args)
        if command == "search":
            return "OK", [b" ".join(uid for uid, (_, seen) in self.mailbox.items() if not seen)]
        if command == "fetch":
            return "OK", [(b"1 (BODY[] {n}", self.mailbox[args[0]][0]), b")"]
        if command == "store":
            raw, _ = self.mailbox[args[0]]
            self.mailbox[args[0]] = (raw, True)
            return "OK", []
        raise AssertionError(command)

    def logout(self):
        self.calls.append(("logout",))


def test_emails_are_parsed_without_attachments():
    fields = parse_email(raw_email("Coder Legal <legal@coder.example>", "Privacy update",
                                   "Plain text part.", "<p>HTML <a href='https://coder.example/legal/dpa'>DPA</a></p>"))
    assert fields["sender"] == "Coder Legal <legal@coder.example>" and fields["subject"] == "Privacy update"
    assert fields["body"].strip() == "Plain text part." and "coder.example/legal/dpa" in fields["html"]
    assert fields["message_id"] == "<x@coder.example>" and fields["received_at"].year == 2026
    assert "PDF" not in fields["body"] and "PDF" not in fields["html"]


async def test_the_imap_poller_records_unseen_messages_and_marks_them_seen():
    mailbox = {b"1": (raw_email("legal@coder.example", "Terms update", f"Effective {long_date(FUTURE)}."), False),
               b"2": (raw_email("x@y.example", "Hi", "hello", message_id="<y@y.example>"), True),
               b"3": (b"not an email at all", False)}
    client = FakeImap(mailbox)
    handled = []

    async def handle(item):
        if not item.sender or "@" not in item.sender:
            raise ValueError("unreadable")
        handled.append(item)

    poller = ImapPoller("imaps://notices:secret@imap.corp.example/INBOX", handle, connect=lambda settings: client)
    assert await poller.poll_once() == 2
    assert [item.subject for item in handled] == ["Terms update"]
    assert all(seen for _, seen in mailbox.values())          # the unreadable one too, so it doesn't fail forever
    assert ("login", "notices") in client.calls and ("select", "INBOX") in client.calls

    def broken(settings):
        raise OSError("mailbox down")
    assert await ImapPoller("imaps://n:s@imap.corp.example/INBOX", handle, connect=broken).poll_once() == 0
    assert asyncio.iscoroutinefunction(poller.run)


def test_imap_connections_verify_the_server_certificate(monkeypatch):
    import ssl

    from privora import notices
    seen = {}

    class Fake:
        def __init__(self, host, port, ssl_context=None, timeout=None):
            seen.update(host=host, port=port, context=ssl_context)

    monkeypatch.setattr(notices.imaplib, "IMAP4_SSL", Fake)
    poller = notices.ImapPoller("imaps://user:pw@mail.example.org:993/INBOX", lambda *_: None)
    poller.connect(poller.settings)
    context = seen["context"]
    assert context is not None and context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname


async def test_previews_stay_inside_the_operators_policy_hosts(workspace):
    """coder.example is on LIVE_POLICY_HOSTS, so an email can't widen reading to another host on its domain."""
    build, pages, hooks, db_factory = workspace
    app = build(notices=True)
    wider = "https://pages.coder.example/legal/terms-2027"
    pages.text[wider] = TRAINING
    async with running(app) as http:
        await app.state.refresh("coder")
        pages.fetched.clear()
        result = (await http.post("/api/notices", headers=MUTATE, json=notice(body=f"New terms: {wider}"))).json()
    assert wider not in pages.fetched and result["preview"] is None
    assert [link["decision"] for link in result["links"]] == ["REFUSED_NOT_ALLOWLISTED"]
