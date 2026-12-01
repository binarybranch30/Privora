"""I5 · Outgoing email, against a real local SMTP sink."""
import csv
import io
from datetime import datetime, timezone
from email import message_from_bytes, policy

import pytest
from sqlalchemy import select

from integration_harness import (CANARIES, DASHBOARD, all_text, anonymous, event, held_change, receipt_strings, signed_in,
                                 stack)  # noqa: F401 - fixture
from privora.db import Service
from privora.integrations import email as mail
from privora.integrations.config import IntegrationSettings, SmtpTarget
from privora.integrations.devsmtp import Sink
from privora.models import Task

OWNERS = ("owners@example.com",)


def mail_settings(sink, **more):
    return {"smtp_url": f"smtp://127.0.0.1:{sink.port}", "email_from": "privora@example.com", "email_to": OWNERS,
            "email_people": {"ana": "ana@example.com"}} | more


def by_kind(sink):
    result = {}
    for _, recipients, raw in sink.messages:
        message = message_from_bytes(raw, policy=policy.default)
        result.setdefault(str(message["X-Privora-Kind"]), []).append((recipients, message, raw))
    return result


async def test_every_email_kind_reaches_the_sink_and_carries_no_document_text(stack):
    build, policies, db_factory = stack
    with Sink() as sink:
        app = build(**mail_settings(sink))
        async with app.router.lifespan_context(app), signed_in(app) as http:
            change_id = await held_change(app, policies)
            hub = app.state.integrations

            # The policy change event sends the review request and the blast-radius notices on its own, once.
            hub.handle(event("policy.changed", change_id=change_id))
            hub.handle(event("policy.changed", change_id=change_id, event_id="evt-2"))
            await hub.settle()
            kinds = by_kind(sink)
            assert len(kinds["review_request"]) == 1 and len(kinds["blast_notice"]) == 2

            for path in ("digest", "weekly", "test"):
                response = await http.post(f"/api/integrations/email/{path}")
                assert response.status_code == 200, response.text
                assert response.json()["sent"]["status"] == "SENT"
            assert (await http.post("/api/integrations/email/review-request", json={"change_id": change_id})).status_code == 200
            kinds = by_kind(sink)

            # Review request: the change, the quote from the published terms, held work by name, the link, sign-in.
            recipients, review, raw = kinds["review_request"][0]
            body = review.get_body(("plain",)).get_content()
            link = f"{DASHBOARD}/#/sandbox/changes/{change_id}"
            assert recipients == list(OWNERS) and "Review Coder's changed terms (version 2)" in review["Subject"]
            assert "AI training: was never used for training, now may be used for training." in body
            assert 'Their terms now say: "We may use customer content to train and improve our models."' in body
            assert "secret.py (confidential), 1 request by Ana" in body
            assert link in body and "sign in to Privora and write your evidence" in body
            assert f'href="{link}"' in review.get_body(("html",)).get_content()

            # Blast radius: to the owners (everyone) and to Ana (her documents), names and counts only.
            notices = {tuple(item[0]): item[1] for item in kinds["blast_notice"]}
            ana = notices[("ana@example.com",)].get_body(("plain",)).get_content()
            assert "secret.py (confidential): 2 deliveries, sent by Ana" in ana and "under version 1" in ana
            assert "ticket.txt" not in ana                              # Ben's ticket went to another service
            assert "Your documents went to Coder" in notices[("ana@example.com",)]["Subject"]

            digest = kinds["digest"][0][1].get_body(("plain",)).get_content()
            assert "1 policy change" in digest and "Coder: 1 request" in digest

            # Weekly summary: the dashboard's own audit CSV attached, byte for byte.
            weekly = kinds["weekly"][0][1]
            attachment = next(part for part in weekly.iter_attachments())
            exported = await http.get("/api/audit/export?format=csv")
            assert attachment.get_filename().startswith("privora-sandbox-audit-") and attachment.get_payload(decode=True) == exported.content
            rows = list(csv.reader(io.StringIO(exported.content.decode("utf-8-sig"))))
            assert len(rows) == 1 + 5                      # header and five tasks

            # No document text, and nothing a receiving service derived from a document, in any email.
            derived = receipt_strings(db_factory)
            assert derived, "the receivers should have produced results to compare against"
            for _, _, raw in sink.messages:
                text = all_text(raw)
                assert not any(canary in text for canary in CANARIES)
                assert not any(item in text for item in derived)

            status = (await http.get("/api/integrations/email")).json()
            assert status["configured"] and status["recent"][0]["status"] == "SENT"


async def test_email_off_failures_and_credentials(stack, monkeypatch):
    build, policies, db_factory = stack
    app = build()
    async with app.router.lifespan_context(app), signed_in(app) as http:
        response = await http.post("/api/integrations/email/test")
        assert response.status_code == 409 and "LIVE_SMTP_URL" in response.json()["detail"]
        status = (await http.get("/api/integrations/email")).json()
        assert not status["configured"] and "LIVE_SMTP_URL" in status["missing"]
        async with anonymous(app) as stranger:
            assert (await stranger.get("/api/integrations/email")).status_code == 401
            assert (await stranger.post("/api/integrations/email/test", headers={"X-Privora-Live": "1"})).status_code == 401
        assert (await http.post("/api/integrations/email/test", headers={"X-Privora-Live": "0"})).status_code == 403

    # A mail server that is down: the request fails with a plain reason, and decisions carry on.
    with Sink() as sink:
        port = sink.port
    app = build(smtp_url=f"smtp://127.0.0.1:{port}", email_from="privora@example.com", email_to=OWNERS)
    async with app.router.lifespan_context(app), signed_in(app) as http:
        change_id = await held_change(app, policies)
        response = await http.post("/api/integrations/email/test")
        assert response.status_code == 502 and response.json()["detail"].startswith("Sending failed")
        hub = app.state.integrations
        hub.handle(event("policy.changed", change_id=change_id))
        await hub.settle()
        assert all(item["status"] == "FAILED" for item in hub.email.status()["recent"])
        with db_factory() as db:
            assert db.scalar(select(Task).where(Task.client_task_id == "c3")).status == "WAITING_POLICY"

    # Wrong credentials are refused, and the password never shows up in an error or the status.
    with Sink(username="privora", password="right-password-123") as sink:
        app = build(smtp_url=f"smtp://privora:wrong-password-456@127.0.0.1:{sink.port}", email_from="privora@example.com", email_to=OWNERS)
        async with app.router.lifespan_context(app), signed_in(app) as http:
            response = await http.post("/api/integrations/email/test")
            assert response.status_code == 502 and "credentials" in response.json()["detail"]
            assert "wrong-password-456" not in response.text
            assert "wrong-password-456" not in (await http.get("/api/integrations/email")).text
        assert sink.messages == [] and set(sink.logins) == {"privora"}

        app = build(smtp_url=f"smtp://privora:right-password-123@127.0.0.1:{sink.port}", email_from="privora@example.com", email_to=OWNERS)
        async with app.router.lifespan_context(app), signed_in(app) as http:
            assert (await http.post("/api/integrations/email/test")).status_code == 200
        assert len(sink.messages) == 1


def test_unencrypted_mail_goes_only_to_this_machine():
    class Remote(SmtpTarget):
        @property
        def loopback(self):
            return False

    composer = mail.Composer(IntegrationSettings(workspace="sandbox", email_from="privora@example.com"), "Test Co")
    with Sink() as sink:
        with pytest.raises(mail.MailError, match="STARTTLS"):
            mail.deliver(Remote("127.0.0.1", sink.port, False), composer.test(to=["a@example.com"]))
        mail.deliver(SmtpTarget("127.0.0.1", sink.port, False), composer.test(to=["a@example.com"]))
    assert len(sink.messages) == 1


def test_names_cannot_inject_headers_and_html_is_escaped():
    composer = mail.Composer(IntegrationSettings(workspace="sandbox", email_from="privora@example.com"), "Evil\r\nBcc: x@example.com")
    change = {"id": 7, "service": "Bad <script>\r\nBcc: y@example.com", "version": 2, "previous_version": 1, "held": 1,
              "enforcement": "REVIEW_REQUIRED", "dimensions": []}
    message = composer.review_request(change, [], to=["a@example.com"])
    assert "Bcc" not in message.keys() and "\n" not in message["Subject"]
    assert "<script>" not in message.get_body(("html",)).get_content()
    assert "&lt;script&gt;" in message.get_body(("html",)).get_content()


def test_digest_and_weekly_schedule():
    at = datetime(2026, 12, 1, 8, 30, tzinfo=timezone.utc)                    # a Tuesday
    assert mail.next_run(at, 9) == datetime(2026, 12, 1, 9, tzinfo=timezone.utc)
    assert mail.next_run(datetime(2026, 12, 1, 9, tzinfo=timezone.utc), 9) == datetime(2026, 12, 2, 9, tzinfo=timezone.utc)
    assert mail.next_run(at, 9, weekday=0) == datetime(2026, 12, 7, 9, tzinfo=timezone.utc)


async def test_no_notice_when_nothing_left_under_the_old_terms(stack):
    build, policies, _ = stack
    from integration_harness import TRAINING
    with Sink() as sink:
        app = build(**mail_settings(sink))
        async with app.router.lifespan_context(app), signed_in(app) as http:
            await app.state.refresh("coder")
            policies["coder"] = TRAINING
            change_id = (await app.state.refresh("coder"))["change_id"]
            response = await http.post("/api/integrations/email/blast-notice", json={"change_id": change_id})
            assert response.status_code == 200 and response.json()["sent"] == []
            assert (await http.post("/api/integrations/email/blast-notice", json={"change_id": 999})).status_code == 404
            assert (await http.post("/api/integrations/email/blast-notice", json={"change_id": 0})).status_code == 422
        assert sink.messages == []
        with app.state.db_factory() as db:
            assert db.get(Service, "coder").approved_version is None
