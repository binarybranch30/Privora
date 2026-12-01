"""I5 · Outgoing email: review requests, the daily digest, blast-radius notices and the weekly summary.

Every message is built from names, counts, versions, the readings' labels, quotes from the provider's *published*
terms and dashboard links. Documents' contents and receivers' results are never read here. An email can't approve
anything: review requests link to the change page, where a person signs in and writes evidence.
"""
import asyncio
import html
import logging
import smtplib
import ssl
from collections import deque
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from sqlalchemy import func, select

from ..db import now
from ..models import Task
from . import readmodel
from .text import change_sentence, clean, is_are, plural, topic_changes
from . import _events

LOG = logging.getLogger(__name__)
SMTP_TIMEOUT = 15


ATTENTION_SUBJECTS = {"work.overdue": "Held work passed its hold limit", "work.stopped": "Held work was stopped",
                      "work.fallback": "A redacted copy will be sent", "work.briefing": "Morning briefing: work waiting"}

class MailError(Exception):
    """Sending failed. The message never contains credentials or addresses."""


class NotConfigured(Exception):
    pass


def deliver(target, message, *, timeout=SMTP_TIMEOUT, context=None):
    """Send one message. TLS from the start for smtps://; STARTTLS for smtp://, required unless the server is local."""
    context = context or ssl.create_default_context()
    try:
        client = (smtplib.SMTP_SSL(target.host, target.port, timeout=timeout, context=context) if target.implicit_tls
                  else smtplib.SMTP(target.host, target.port, timeout=timeout))
        with client:
            client.ehlo()
            if not target.implicit_tls:
                if client.has_extn("starttls"):
                    client.starttls(context=context)
                    client.ehlo()
                elif not target.loopback:
                    raise MailError("The mail server doesn't offer STARTTLS; Privora sends unencrypted mail only to this machine")
            if target.username:
                client.login(target.username, target.password)
            refused = client.send_message(message)
            if refused:
                raise MailError(f"The mail server refused {plural(len(refused), 'recipient')}")
    except MailError:
        raise
    except smtplib.SMTPAuthenticationError:
        raise MailError("The mail server refused the credentials in LIVE_SMTP_URL") from None
    except (smtplib.SMTPException, OSError, ssl.SSLError) as error:
        raise MailError(f"Sending failed ({type(error).__name__})") from None


def next_run(at, hour, weekday=None):
    """The next time at `hour`:00 UTC (on `weekday`, Monday = 0, when given) strictly after `at`."""
    at = at.astimezone(timezone.utc)
    candidate = at.replace(hour=hour, minute=0, second=0, microsecond=0)
    while candidate <= at or (weekday is not None and candidate.weekday() != weekday):
        candidate += timedelta(days=1)
    return candidate


def quote_of(state):
    quotes = (state or {}).get("quotes") or []
    return clean(quotes[0], 300) if quotes else ""


class Composer:
    """Builds messages. Plain text plus an HTML alternative from the same lines, every value escaped."""

    def __init__(self, settings, workspace_name):
        self.settings = settings
        self.workspace_name = clean(workspace_name, 60)

    def link(self, *parts):
        path = "/".join(str(part) for part in parts)
        return f"{self.settings.dashboard_url}/#/{self.settings.workspace}/{path}" if path else f"{self.settings.dashboard_url}/#/{self.settings.workspace}"

    def message(self, subject, lines, *, to, kind):
        """`lines`: strings, ("link", label, url), ("item", text) or ("heading", text)."""
        message = EmailMessage()
        message["Subject"] = clean(f"[Privora · {self.workspace_name}] {subject}", 200)
        message["From"] = self.settings.email_from
        message["To"] = ", ".join(to)
        message["Date"] = formatdate(localtime=False)
        message["Message-ID"] = make_msgid(domain="privora.invalid")
        message["Auto-Submitted"] = "auto-generated"
        message["X-Privora-Workspace"] = self.settings.workspace
        message["X-Privora-Kind"] = kind
        text, markup, in_list = [], [], False
        for line in lines:
            item = isinstance(line, tuple) and line[0] == "item"
            if item != in_list:
                markup.append("<ul>" if item else "</ul>")
                in_list = item
            if isinstance(line, tuple) and line[0] == "link":
                text.append(f"{line[1]}: {line[2]}")
                markup.append(f'<p><a href="{html.escape(line[2], quote=True)}">{html.escape(line[1])}</a></p>')
            elif item:
                text.append(f"  - {line[1]}")
                markup.append(f"<li>{html.escape(line[1])}</li>")
            elif isinstance(line, tuple) and line[0] == "heading":
                text.extend(["", line[1]])
                markup.append(f"<h3>{html.escape(line[1])}</h3>")
            elif line:
                text.append(line)
                markup.append(f"<p>{html.escape(line)}</p>")
            else:
                text.append("")
        if in_list:
            markup.append("</ul>")
        footer = ("This message was sent by Privora. It can't approve, cancel or change anything; "
                  "every decision is made in the dashboard by a signed-in person.")
        message.set_content("\n".join(text + ["", footer]) + "\n")
        message.add_alternative('<!doctype html><html><body style="font-family:system-ui,sans-serif;line-height:1.5">'
                                + "".join(markup) + f'<p style="color:#666;font-size:12px">{html.escape(footer)}</p></body></html>',
                                subtype="html")
        return message

    # ------------------------------------------------------------ the four kinds
    def review_request(self, change, held_groups, *, to):
        version = change.get("version")
        service = clean(change.get("service"))
        lines = [change_sentence(change), ("heading", "What changed")]
        for item in change.get("dimensions") or []:
            topic = topic_changes([item])
            if not topic:
                continue
            label, before, after = topic[0]
            said = quote_of(item.get("after"))
            lines.append(("item", f"{label}: was {before}, now {after}." + (f' Their terms now say: "{said}"' if said else "")))
        if held_groups:
            lines.append(("heading", "Held because of this change"))
            for group in held_groups[:10]:
                lines.append(("item", f"{clean(group['resource']['title'])} ({group['resource']['classification'].lower()}), "
                                      f"{plural(group['count'], 'request')} by {clean(group['actor']['name'])}"))
        lines += ["", ("link", "Open the change in Privora", self.link("changes", change["id"])),
                  "Approving needs you to sign in to Privora and write your evidence on that page."]
        return self.message(f"Review {service}'s changed terms" + (f" (version {version})" if version else ""), lines,
                            to=to, kind="review_request")

    def blast_notice(self, change, version_entry, *, to, only_agent=None):
        service = clean(change.get("service"))
        previous = change.get("previous_version")
        documents = version_entry.get("documents") or []
        if only_agent:
            documents = [item for item in documents if only_agent in item.get("agents", [])]
        lines = [f"{service} changed its terms (now version {change.get('version')}). "
                 f"These documents were sent to {service} under version {previous}, which no longer applies:"]
        for item in documents[:50]:
            agents = ", ".join(clean(name, 40) for name in item.get("agents", []))
            lines.append(("item", f"{clean(item['title'])} ({item['classification'].lower()}): "
                                  f"{plural(item['deliveries'], 'delivery', 'deliveries')}" + (f", sent by {agents}" if agents else "")))
        if len(documents) > 50:
            lines.append(("item", f"and {len(documents) - 50} more (see the dashboard)"))
        topics = topic_changes(change.get("dimensions"))
        if topics:
            lines.append(("heading", "What changed"))
            lines += [("item", f"{topic}: was {before}, now {after}.") for topic, before, after in topics]
        lines += ["", "Delivered data can't be recalled. This notice lists names and counts only, for your review.",
                  ("link", "See the blast radius in Privora", self.link("changes", change["id"]))]
        subject = f"Your documents went to {service}, whose terms changed" if only_agent else f"Documents sent to {service} before its terms changed"
        return self.message(subject, lines, to=to, kind="blast_notice")

    def digest(self, *, changes, held, groups, reviews, counts, to):
        held_total = sum(item["held"] for item in held)
        lines = [f"In the last 24 hours: {plural(len(changes), 'policy change')}, "
                 f"{plural(int(counts.get('DELIVERED', 0)), 'request')} delivered, {int(counts.get('BLOCKED', 0))} blocked. "
                 f"{plural(held_total, 'request')} {is_are(held_total)} held now."]
        if changes:
            lines.append(("heading", "What changed"))
            lines += [("item", change_sentence(change)) for change in changes[:10]]
        if held:
            lines.append(("heading", "Held now"))
            lines += [("item", f"{clean(item['service'])}: {plural(item['held'], 'request')}") for item in held]
            lines += [("item", f"{clean(g['document'])} to {clean(g['service'])} by {clean(g['agent'])}: {g['held']}") for g in groups[:5]]
        if reviews:
            lines.append(("heading", "Approved or withdrawn"))
            lines += [("item", f"{clean(r['service'])} version {r['version']}: {'withdrawn' if r['action'] == 'REVOKED' else 'approved'}")
                      for r in reviews[:10]]
        lines += ["", ("link", "Open Privora", self.link("overview"))]
        return self.message(f"Daily digest: {plural(len(changes), 'change')}, {held_total} held", lines, to=to, kind="digest")

    def weekly(self, *, counts, changes, reviews, csv_name, csv_bytes, truncated, to):
        lines = ["Privora's decisions over the last 7 days:"]
        for status in ("DELIVERED", "WAITING_POLICY", "BLOCKED", "CANCELLED", "EXPIRED", "INTERRUPTED", "FAILED"):
            if counts.get(status):
                lines.append(("item", f"{status.replace('_', ' ').lower()}: {counts[status]}"))
        lines += ["", f"{plural(len(changes), 'policy change')} observed; "
                      f"{plural(sum(r['action'] == 'APPROVED' for r in reviews), 'approval')} and "
                      f"{plural(sum(r['action'] == 'REVOKED' for r in reviews), 'withdrawal')} recorded.",
                  f"The audit export is attached ({csv_name})" + (", truncated to the newest rows." if truncated else "."),
                  ("link", "Open Privora", self.link("activity"))]
        message = self.message("Weekly compliance summary", lines, to=to, kind="weekly")
        message.add_attachment(csv_bytes, maintype="text", subtype="csv", filename=csv_name)
        return message

    def test(self, *, to):
        return self.message("Test message", ["Email from Privora works for this workspace."], to=to, kind="test")


class EmailService:
    def __init__(self, ctx):
        self.ctx = ctx
        self.settings = ctx.settings
        self.composer = Composer(ctx.settings, ctx.registry.workspace.name)
        self.sent_keys = set()
        self.log = deque(maxlen=50)
        self.deliver = deliver  # replaceable in tests

    # ------------------------------------------------------------ plumbing
    def require(self, *, owners=True):
        """Owners' mail (review requests, digests, the weekly summary) needs LIVE_EMAIL_TO; blast notices can go to
        LIVE_EMAIL_PEOPLE alone."""
        if not (self.settings.email_ready and (self.settings.email_to or (not owners and self.settings.email_people))):
            raise NotConfigured("Email is off. Set " + ", ".join(self.settings.email_missing() or ["LIVE_EMAIL_TO"])
                                + " in the workspace env file.")

    async def send(self, message, *, key=None):
        recipients = [part.strip() for part in str(message["To"]).split(",") if part.strip()]
        entry = {"at": now(), "kind": str(message["X-Privora-Kind"]), "subject": str(message["Subject"]),
                 "recipients": len(recipients), "status": "SENT", "error": None}
        try:
            await asyncio.to_thread(self.deliver, self.settings.smtp, message)
        except MailError as error:
            entry.update(status="FAILED", error=str(error))
            LOG.warning("Email (%s) failed: %s", entry["kind"], error)
            self.log.appendleft(entry)
            raise
        if key:
            self.sent_keys.add(key)
        self.log.appendleft(entry)
        return entry

    def status(self):
        return {"configured": bool(self.settings.email_ready and self.settings.email_to), "missing": self.settings.email_missing(),
                "from": self.settings.email_from, "to": list(self.settings.email_to),
                "people": sorted(self.settings.email_people), "schedule": self.settings.email_schedule,
                "digest_hour_utc": self.settings.digest_hour_utc, "weekly_weekday": self.settings.weekly_weekday,
                "recent": list(self.log)}

    # ------------------------------------------------------------ kinds
    async def change(self, change_id):
        return await self.ctx.endpoints.get("/api/changes/{change_id}", change_id=change_id)

    async def review_request(self, change_id, *, force=False):
        self.require()
        key = ("review_request", change_id)
        if key in self.sent_keys and not force:
            return None
        change = await self.change(change_id)
        return await self.send(self.composer.review_request(change, change.get("held_groups") or [], to=list(self.settings.email_to)),
                               key=key)

    async def blast_notices(self, change_id, *, force=False):
        """One notice to the owners, and one to each agent's owner listed in LIVE_EMAIL_PEOPLE, for the documents
        that left under the version this change replaced. Nothing is sent when nothing left under it."""
        self.require(owners=False)
        key = ("blast_notice", change_id)
        if key in self.sent_keys and not force:
            return []
        change = await self.change(change_id)
        previous = change.get("previous_version")
        if previous is None:
            return []
        radius = await self.ctx.endpoints.get("/api/services/{service_id}/blast-radius", service_id=change["service_id"], version=previous)
        entry = next((item for item in radius.get("versions", []) if item.get("version") == previous), None)
        if not entry or not entry.get("deliveries"):
            self.sent_keys.add(key)
            return []
        sent = []
        if self.settings.email_to:
            sent.append(await self.send(self.composer.blast_notice(change, entry, to=list(self.settings.email_to))))
        names = {actor.id: actor.name for actor in self.ctx.registry.actors}
        for agent in entry.get("agents", []):
            address = self.settings.email_people.get(agent["id"])
            if address:
                sent.append(await self.send(self.composer.blast_notice(change, entry, to=[address], only_agent=names.get(agent["id"], agent["name"]))))
        self.sent_keys.add(key)
        return sent

    async def digest(self):
        self.require()
        start = readmodel.since(1)
        with self.ctx.db_factory() as db:
            change_ids = [row.id for row in readmodel.changes_since(db, start)]
            held, groups = readmodel.held_by_service(db), readmodel.held_groups(db)
            reviews = readmodel.reviews_since(db, start)
            counts = dict(db.execute(select(Task.status, func.count()).where(Task.created_at >= start).group_by(Task.status)).all())
        changes = [await self.change(change_id) for change_id in change_ids[:10]]
        return await self.send(self.composer.digest(changes=changes, held=held, groups=groups, reviews=reviews, counts=counts,
                                                    to=list(self.settings.email_to)))

    async def weekly(self):
        self.require()
        start = readmodel.since(7)
        with self.ctx.db_factory() as db:
            counts = dict(db.execute(select(Task.status, func.count()).where(Task.created_at >= start).group_by(Task.status)).all())
            changes = readmodel.changes_since(db, start)
            reviews = readmodel.reviews_since(db, start)
        export = await self.ctx.endpoints.get("/api/audit/export", format="csv")
        name = export.headers.get("content-disposition", "").split('filename="')[-1].rstrip('"') or "privora-audit.csv"
        truncated = export.headers.get("x-privora-export-truncated") == "true"
        return await self.send(self.composer.weekly(counts=counts, changes=changes, reviews=reviews, csv_name=name,
                                                    csv_bytes=bytes(export.body), truncated=truncated, to=list(self.settings.email_to)))

    async def test(self):
        self.require()
        return await self.send(self.composer.test(to=list(self.settings.email_to)))

    # ------------------------------------------------------------ events and schedule
    async def on_event(self, event):
        if not self.settings.email_ready:
            return
        data = _events.normalise(event)
        if event.get("type") in _events.ATTENTION:
            await self.attention(event, data)
            return
        change_id = data.get("change_id")
        if not isinstance(change_id, int):
            return
        if event.get("type") in {"policy.changed", "review.needed", "work.held"}:
            change = await self.change(change_id)
            if change.get("enforcement") != "APPROVED" and change.get("previous_version") is not None:
                if self.settings.email_to:
                    await self.review_request(change_id)
                await self.blast_notices(change_id)

    async def attention(self, event, data):
        """Overdue, stopped or redacted work, and the morning briefing, emailed to the owners as the event says it."""
        key = f"event-{event.get('id')}"
        if not (self.settings.email_to and data.get("text")) or key in self.sent_keys:
            return
        subject = ATTENTION_SUBJECTS.get(event.get("type"), "Held work needs attention")
        lines = [data["text"]] + ([("link", "Open in Privora", event["link"])] if event.get("link") else [])
        await self.send(self.composer.message(subject, lines, to=list(self.settings.email_to), kind=event["type"]), key=key)

    async def scheduler(self):
        """Daily digest at the configured hour (UTC) and the weekly summary on the configured day."""
        while True:
            current = datetime.now(timezone.utc)
            daily = next_run(current, self.settings.digest_hour_utc)
            weekly = next_run(current, self.settings.digest_hour_utc, self.settings.weekly_weekday)
            await asyncio.sleep(max(1.0, (daily - current).total_seconds()))
            for job in ([self.digest, self.weekly] if daily == weekly else [self.digest]):
                try:
                    await job()
                except (MailError, NotConfigured):
                    pass  # recorded in the send log
                except Exception as error:  # noqa: BLE001 - a scheduled email must never stop the instance
                    LOG.warning("Scheduled email failed (%s)", type(error).__name__)
