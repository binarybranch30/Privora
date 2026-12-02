"""Vendor-notice inbox: "we're updating our privacy policy" emails.

Optional and off by default (`LIVE_NOTICES=on`). Providers email customers before their terms change,
often 30 days ahead with an effective date. A notice arrives through `POST /api/notices` (an automation
token with the `refresh` scope, or a signed-in administrator) or the optional IMAP poller, and Privora:

1. matches the sender's registrable domain to a watched provider (or `LIVE_NOTICE_SENDERS`);
2. pulls the effective date and the links out of the text with deterministic patterns;
3. re-reads that provider's *configured* terms page now, through the normal monitor path;
4. if the email links a "new terms" page on the provider's own domain, reads it as a **preview** and
   evaluates it against the current rule, without storing a version or touching any approval or task;
5. records the notice (the read model behind "upcoming changes") and publishes `notice.received`.

A notice is untrusted input. It never changes a claim, an approval or a decision, and a link on any
other domain is never fetched (it is recorded as refused). The sender address can be forged; the worst
a forged notice can do is cause a re-read of a page Privora already watches and a preview read on that
provider's own domain.
"""
import asyncio
import email
import email.policy
import hashlib
import imaplib
import logging
import re
import ssl
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from email.utils import parseaddr
from typing import Annotated
from urllib.parse import unquote

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import JSON, Date, DateTime, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column

from .claims import DIMENSIONS, LABELS, describe, extract_claims, summarize
from .db import Base, Rule, Service, now
from .engine import requirement_steps
from .live_fetch import FetchError, SiteScope, permitted_url, registrable_domain
from .live_models import LiveResource, LiveSource
from .policy_state import current_requirements, version_row, version_states

LOG = logging.getLogger(__name__)
MAX_LINKS = 50
REFRESH_COOLDOWN_SECONDS = 30
# New terms that reach back to content already sent ("applies to content you previously submitted"). Deterministic:
# the quoted sentence is shown to a person; nothing is decided from it.
RETROACTIVE = re.compile(
    r"\b(?:previously|already|earlier|past)\s+(?:submitted|provided|shared|uploaded|sent|stored|collected)\b"
    r"|\b(?:existing|historical|past|prior)\s+(?:content|data|conversations?|chats?|prompts?|inputs?|files?)\b"
    r"|\bapplies?\s+to\s+(?:all\s+)?(?:content|data)\s+(?:you\s+)?(?:have\s+)?(?:previously|already)\b"
    r"|\b(?:before|prior\s+to)\s+(?:the\s+)?(?:effective\s+date|this\s+update|these\s+changes)\b", re.I)


def retroactive_quote(text):
    """The first sentence suggesting the new terms also cover content sent before they take effect, or None."""
    for sentence in re.split(r"(?<=[.!?])\s+", " ".join((text or "").split())):
        if RETROACTIVE.search(sentence):
            return sentence[:400]
    return None


TERMS_WORDS = re.compile(r"privacy|terms|legal|policy|policies|dpa|data[-_ ]?processing|tos|agreement|updates?|changes?", re.I)
DOMAIN = re.compile(r"(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")


class VendorNotice(Base):
    __tablename__ = "vendor_notices"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(16))                     # API, IMAP
    submitted_by: Mapped[str | None] = mapped_column(String(80))        # token name, "admin" or "imap"
    message_id: Mapped[str | None] = mapped_column(String(200), unique=True)
    sender: Mapped[str] = mapped_column(String(320))
    sender_domain: Mapped[str | None] = mapped_column(String(253))
    subject: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)                             # the vendor's own text, kept for audit
    service_id: Mapped[str | None] = mapped_column(String(80), index=True)
    status: Mapped[str] = mapped_column(String(24))                     # MATCHED, UNMATCHED, AMBIGUOUS_SENDER
    effective_date: Mapped[date | None] = mapped_column(Date)
    effective_quote: Mapped[str | None] = mapped_column(Text)
    links: Mapped[list] = mapped_column(JSON, default=list)
    refresh: Mapped[dict | None] = mapped_column(JSON)
    preview: Mapped[dict | None] = mapped_column(JSON)
    candidates: Mapped[list | None] = mapped_column(JSON)              # services sharing the sender's domain


class NoticeInput(BaseModel):
    """One email. Plain text in `body`; the HTML part, when there is one, in `html` (used for links and text)."""
    sender: Annotated[str, Field(min_length=3, max_length=320)]
    subject: Annotated[str, Field(max_length=300)] = ""
    body: Annotated[str, Field(max_length=100_000)] = ""
    html: Annotated[str, Field(max_length=300_000)] = ""
    received_at: datetime | None = None
    message_id: Annotated[str, Field(max_length=200)] | None = None

    @field_validator("sender")
    @classmethod
    def has_domain(cls, value):
        if sender_domain(value) is None:
            raise ValueError("sender must be an email address such as legal@provider.com")
        return value.strip()


# ------------------------------------------------------------------ configuration
def parse_senders(spec):
    """LIVE_NOTICE_SENDERS=service_id=domain1,domain2;service_id2=domain3 -> {service_id: {domains}}."""
    mapping = {}
    for number, entry in enumerate([item.strip() for item in (spec or "").split(";") if item.strip()], start=1):
        service_id, _, domains = entry.partition("=")
        service_id = service_id.strip()
        names = {item.strip().lower().rstrip(".") for item in domains.split(",") if item.strip()}
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,79}", service_id) or not names or not all(DOMAIN.fullmatch(n) for n in names):
            raise ValueError(f"LIVE_NOTICE_SENDERS entry {number} must be service_id=domain.com,other.com")
        mapping.setdefault(service_id, set()).update(names)
    return mapping


@dataclass(frozen=True)
class ImapSettings:
    host: str
    port: int
    user: str
    password: str
    mailbox: str


def parse_imap_url(url):
    """imaps://user:password@host:993/INBOX. TLS only: plain imap:// is refused."""
    try:
        parsed = httpx.URL(url)
    except httpx.InvalidURL:
        raise ValueError("LIVE_NOTICE_IMAP must look like imaps://user:password@host:993/INBOX") from None
    if parsed.scheme != "imaps" or not parsed.host or not parsed.username or not parsed.password:
        raise ValueError("LIVE_NOTICE_IMAP must look like imaps://user:password@host:993/INBOX")
    return ImapSettings(parsed.host, parsed.port or 993, unquote(parsed.username), unquote(parsed.password),
                        unquote(parsed.path.strip("/")) or "INBOX")


# ------------------------------------------------------------------ deterministic extraction
def sender_domain(sender):
    _, address = parseaddr(sender or "")
    if "@" not in address:
        return None
    domain = address.rsplit("@", 1)[1].strip().lower().rstrip(".")
    try:
        domain = domain.encode("idna").decode("ascii")
    except UnicodeError:
        return None
    return domain if DOMAIN.fullmatch(domain) else None


def site_of(host):
    try:
        return registrable_domain(host)
    except (FetchError, ValueError):
        return None


URL_IN_TEXT = re.compile(r"""https?://[^\s<>"'()\[\]{}]+""", re.I)


def html_text(html):
    soup = BeautifulSoup(html, "html.parser")
    for element in soup.select("script,style"):
        element.decompose()
    return "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())


def extract_links(text, html=""):
    """Every http(s) link in the text and the HTML hrefs, in order, de-duplicated, at most MAX_LINKS."""
    found = [match.group(0).rstrip(".,;:!?*_'\"") for match in URL_IN_TEXT.finditer(text or "")]
    if html:
        soup = BeautifulSoup(html, "html.parser")
        found += [anchor.get("href", "").strip() for anchor in soup.find_all("a") if anchor.get("href")]
        found += [match.group(0).rstrip(".,;:!?*_'\"") for match in URL_IN_TEXT.finditer(html_text(html))]
    links = []
    for link in found:
        if link.lower().startswith(("http://", "https://")) and link not in links:
            links.append(link)
    return links[:MAX_LINKS]


MONTHS = {name: number for number, names in enumerate([
    ("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"), ("may",), ("june", "jun"),
    ("july", "jul"), ("august", "aug"), ("september", "sep", "sept"), ("october", "oct"), ("november", "nov"),
    ("december", "dec")], start=1) for name in names}
MONTH = r"(?P<month>" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?"
DAY = r"(?P<day>[0-3]?\d)(?:st|nd|rd|th)?"
YEAR = r"(?P<year>20\d\d)"
DATE_PATTERNS = [
    re.compile(rf"\b{MONTH}\s+{DAY},?\s+{YEAR}\b", re.I),                         # January 1, 2027
    re.compile(rf"\b{DAY}\s+(?:of\s+)?{MONTH},?\s+{YEAR}\b", re.I),               # 1 January 2027
    re.compile(r"\b(?P<year>20\d\d)-(?P<month>[01]\d)-(?P<day>[0-3]\d)\b"),       # 2027-01-01
    re.compile(rf"\b{MONTH}\s+{DAY}\b(?!,?\s*\d)", re.I),                          # January 1 (year inferred)
    re.compile(rf"\b{DAY}\s+(?:of\s+)?{MONTH}\b(?!,?\s*\d)", re.I),               # 1 January (year inferred)
]
# Sentences that say when new terms apply. Strong wording wins over "from" / "starting".
STRONG = re.compile(r"\beffective\b|\btakes?\s+effect\b|\btaking\s+effect\b|\bcomes?\s+into\s+(?:force|effect)\b|"
                    r"\bgo(?:es)?\s+into\s+effect\b|\bwill\s+(?:apply|be\s+effective|become\s+effective)\b|\bin\s+effect\s+(?:from|on|as\s+of)\b", re.I)
WEAK = re.compile(r"\b(?:from|starting|beginning|as\s+of|on\s+and\s+after|on)\b", re.I)
NOT_EFFECTIVE = re.compile(r"\blast\s+(?:updated|modified|revised)\b|\bdated\b|\bpublished\s+on\b|\bsent\s+on\b", re.I)
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'(]|https?://)|\n+")   # "Jan. 3rd" stays one sentence


def _date(match, received):
    groups = match.groupdict()
    month = groups["month"]
    month = int(month) if month.isdigit() else MONTHS[month.lower().rstrip(".")]
    year = int(groups["year"]) if groups.get("year") else None
    try:
        if year is not None:
            return date(year, month, int(groups["day"]))
        candidate = date(received.year, month, int(groups["day"]))
        # No year: the next such date on or after the day the notice was received.
        return candidate if candidate >= received - timedelta(days=1) else date(received.year + 1, month, int(groups["day"]))
    except ValueError:
        return None


def extract_effective_date(text, received):
    """(date, sentence) for when the new terms apply, or (None, None). Deterministic: a date counts only
    in a sentence that says the terms take effect then; "last updated" dates are ignored."""
    best = None
    for sentence in SENTENCE.split(text or ""):
        sentence = " ".join(sentence.split())
        if not sentence or len(sentence) > 600:
            continue
        strong, weak = bool(STRONG.search(sentence)), bool(WEAK.search(sentence))
        if not (strong or weak) or (NOT_EFFECTIVE.search(sentence) and not strong):
            continue
        for pattern in DATE_PATTERNS:
            match = pattern.search(sentence)
            found = _date(match, received) if match else None
            if found:
                rank = 0 if strong else 1
                if best is None or rank < best[0]:
                    best = (rank, found, sentence)
                break
        if best and best[0] == 0:
            break
    return (best[1], best[2][:400]) if best else (None, None)


# ------------------------------------------------------------------ emails from IMAP
def parse_email(raw):
    """A NoticeInput dict from a raw RFC 822 message: sender, subject, text and HTML parts, date, Message-ID."""
    message = email.message_from_bytes(raw, policy=email.policy.default)
    text, html = "", ""
    for part in message.walk() if message.is_multipart() else [message]:
        if part.get_content_maintype() == "multipart" or part.get_filename():
            continue
        kind = part.get_content_type()
        try:
            content = part.get_content()
        except (LookupError, ValueError):
            continue
        if kind == "text/plain" and not text and isinstance(content, str):
            text = content
        elif kind == "text/html" and not html and isinstance(content, str):
            html = content
    received = None
    if message["date"]:
        try:
            received = email.utils.parsedate_to_datetime(str(message["date"]))
        except (TypeError, ValueError):
            received = None
    return {"sender": str(message["from"] or ""), "subject": " ".join(str(message["subject"] or "").split())[:300],
            "body": text[:100_000], "html": html[:300_000], "received_at": received,
            "message_id": (str(message["message-id"]).strip()[:200] or None) if message["message-id"] else None}


def connect_verified(settings):
    """IMAPS with the server's certificate and host name checked. imaplib's default context checks neither,
    which would let anyone on the network path read the mailbox password and inject forged notices."""
    return imaplib.IMAP4_SSL(settings.host, settings.port, ssl_context=ssl.create_default_context(), timeout=30)


class ImapPoller:
    """Read unseen messages from one mailbox over IMAPS and hand each to the inbox. Off unless LIVE_NOTICE_IMAP is set."""

    def __init__(self, url, handle, *, seconds=300, connect=None, batch=20):
        self.settings = parse_imap_url(url)
        self.handle, self.seconds, self.batch = handle, seconds, batch
        self.connect = connect or connect_verified


    def fetch_unseen(self):
        """Blocking: returns [(uid, raw bytes)] for up to `batch` unseen messages. Runs in a worker thread."""
        client = self.connect(self.settings)
        try:
            client.login(self.settings.user, self.settings.password)
            client.select(self.settings.mailbox)
            status, data = client.uid("search", None, "UNSEEN")
            if status != "OK":
                return []
            messages = []
            for uid in (data[0] or b"").split()[: self.batch]:
                status, parts = client.uid("fetch", uid, "(BODY.PEEK[])")
                if status == "OK":
                    raw = next((part[1] for part in parts if isinstance(part, tuple)), None)
                    if raw:
                        messages.append((uid, raw))
            return messages
        finally:
            try:
                client.logout()
            except Exception:  # noqa: BLE001
                pass

    def mark_seen(self, uids):
        if not uids:
            return
        client = self.connect(self.settings)
        try:
            client.login(self.settings.user, self.settings.password)
            client.select(self.settings.mailbox)
            for uid in uids:
                client.uid("store", uid, "+FLAGS", r"(\Seen)")
        finally:
            try:
                client.logout()
            except Exception:  # noqa: BLE001
                pass

    async def poll_once(self):
        """One pass. Returns how many messages were recorded. A message that fails stays unseen for the next pass."""
        try:
            messages = await asyncio.to_thread(self.fetch_unseen)
        except Exception as error:  # noqa: BLE001 - a mailbox outage must not stop the instance
            LOG.warning("Notice mailbox read failed (%s)", type(error).__name__)
            return 0
        done = []
        for uid, raw in messages:
            try:
                fields = parse_email(raw)
                await self.handle(NoticeInput.model_validate(fields))
                done.append(uid)
            except Exception as error:  # noqa: BLE001
                LOG.warning("Notice from the mailbox was not recorded (%s)", type(error).__name__)
                done.append(uid)     # an unreadable message would fail forever: mark it seen, it is logged
        try:
            await asyncio.to_thread(self.mark_seen, done)
        except Exception as error:  # noqa: BLE001
            LOG.warning("Notice mailbox update failed (%s)", type(error).__name__)
        return len(done)

    async def run(self):
        while True:
            await self.poll_once()
            await asyncio.sleep(self.seconds)


# ------------------------------------------------------------------ the inbox
def _aware(value):
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _state_text(state):
    if state is None or (state.value is None and state.status == "MISSING"):
        return "not stated"
    if state.value is not None:
        return describe(state.dimension, state.value)
    return "unclear wording"


class NoticeInbox:
    """Receives notices for one workspace. Everything it needs comes in from the app, so tests can inject it."""

    def __init__(self, *, registry, db_factory, catalogue, refresh, fetch, senders=None, publish=None, link=None,
                 allowed_hosts=frozenset()):
        self.registry, self.db_factory = registry, db_factory
        # The operator's LIVE_POLICY_HOSTS. A service whose terms page is on it may only be previewed on it too,
        # so an email can't widen what Privora reads beyond what normal monitoring reads.
        self.allowed_hosts = frozenset(host.lower() for host in allowed_hosts)
        self.catalogue, self.refresh, self.fetch = catalogue, refresh, fetch
        self.senders = senders or {}
        self.publish = publish or (lambda *args, **kwargs: None)
        self.link = link or (lambda *parts: None)
        self.last_refresh: dict = {}

    # -------------------------------------------------- matching
    def watched(self, db):
        """service_id -> (name, configured url, registrable domain or None, fixture) for every watched service."""
        items = {}
        for service_id, config in self.catalogue(db).items():
            source, service = db.get(LiveSource, service_id), db.get(Service, service_id)
            if source is None or service is None:
                continue
            host = httpx.URL(source.configured_url).host
            items[service_id] = (service.name, source.configured_url, site_of(host), bool(source.fixture))
        return items

    def match(self, db, domain, subject, text):
        """(status, service_id or None, candidates). A sender matches by registrable domain or LIVE_NOTICE_SENDERS."""
        watched = self.watched(db)
        site = site_of(domain)
        candidates = sorted(service_id for service_id, (_, _, service_site, _) in watched.items()
                            if (site and service_site == site)
                            or any(domain == item or domain.endswith("." + item) for item in self.senders.get(service_id, ())))
        if not candidates:
            return "UNMATCHED", None, []
        if len(candidates) == 1:
            return "MATCHED", candidates[0], candidates
        # Several products on one domain: the one the email names, if exactly one is named.
        haystack = f"{subject}\n{text}".lower()
        named = [service_id for service_id in candidates if watched[service_id][0].lower() in haystack]
        if len(named) == 1:
            return "MATCHED", named[0], candidates
        return "AMBIGUOUS_SENDER", None, candidates

    # -------------------------------------------------- links
    def classify_links(self, links, service):
        """Decide for each link whether it may be read. Nothing is fetched here."""
        _, configured, site, fixture = service
        scope = SiteScope(site) if site else None
        configured_key = _key(configured)
        result, preview = [], None
        for link in links:
            entry = {"url": link[:500], "host": None, "decision": None}
            try:
                url = httpx.URL(link)
                entry["host"] = url.host
            except httpx.InvalidURL:
                entry["decision"] = "INVALID"
                result.append(entry)
                continue
            configured_host = (httpx.URL(configured).host or "").lower() if configured else ""
            if _key(link) == configured_key:
                entry["decision"] = "CONFIGURED_PAGE"           # re-read anyway, through the monitor
            elif scope is None or fixture or url.host not in scope:
                entry["decision"] = "REFUSED_OTHER_DOMAIN" if not (fixture and scope and url.host in scope) else "REFUSED_FIXTURE"
            elif configured_host in self.allowed_hosts and (url.host or "").lower() not in self.allowed_hosts:
                entry["decision"] = "REFUSED_NOT_ALLOWLISTED"   # stays inside LIVE_POLICY_HOSTS, like the monitor
            else:
                try:
                    permitted_url(link, scope)
                except FetchError:
                    entry["decision"] = "REFUSED_NOT_HTTPS"
                else:
                    if preview is None and TERMS_WORDS.search(url.path or ""):
                        entry["decision"], preview = "PREVIEW", link
                    else:
                        entry["decision"] = "SAME_DOMAIN_NOT_READ"
            result.append(entry)
        return result, preview, scope

    # -------------------------------------------------- receiving
    async def receive(self, notice: NoticeInput, *, source="API", submitted_by=None):
        received = _aware(notice.received_at) or now()
        text = notice.body or (html_text(notice.html) if notice.html else "")
        if notice.message_id:
            with self.db_factory() as db:
                existing = db.scalar(select(VendorNotice).where(VendorNotice.message_id == notice.message_id))
                if existing is not None:
                    return self.view(db, existing) | {"duplicate": True}
        domain = sender_domain(notice.sender)
        effective, quote = extract_effective_date(f"{notice.subject}\n{text}", received.date())
        links = extract_links(notice.body, notice.html)
        with self.db_factory() as db:
            status, service_id, candidates = self.match(db, domain, notice.subject, text)
            service = self.watched(db).get(service_id) if service_id else None
        link_entries, preview_url, scope = (self.classify_links(links, service) if service
                                            else ([{"url": item[:500], "host": _host(item), "decision": "NOT_READ_UNMATCHED"}
                                                   for item in links], None, None))
        refreshed = await self._refresh(service_id) if service_id else None
        preview = await self._preview(service_id, preview_url, scope) if preview_url else None
        row = VendorNotice(
            id=str(uuid.uuid4()), received_at=received, source=source, submitted_by=(submitted_by or "")[:80] or None,
            message_id=notice.message_id, sender=notice.sender[:320], sender_domain=domain, subject=notice.subject[:300],
            body=(text or "")[:20_000], service_id=service_id, status=status, effective_date=effective,
            effective_quote=quote, links=link_entries, refresh=refreshed, preview=preview,
            candidates=candidates if len(candidates) > 1 else None)
        with self.db_factory.begin() as db:
            db.add(row)
        with self.db_factory() as db:
            view = self.view(db, db.get(VendorNotice, row.id))
        self.publish("notice.received", {
            "notice_id": row.id, "status": status, "sender_domain": domain, "subject": row.subject,
            "service": view["service"], "effective_date": view["effective_date"], "days_until": view["days_until"],
            "refresh": (refreshed or {}).get("status"), "preview": (preview or {}).get("outcome"),
            "links": {"total": len(link_entries),
                      "refused": sum(1 for item in link_entries if item["decision"].startswith("REFUSED"))},
            "text": view["summary"]}, link=view["link"])
        return view

    async def _refresh(self, service_id):
        """Read the configured page now, unless it was read for a notice in the last 30 seconds."""
        last = self.last_refresh.get(service_id)
        if last and (now() - last).total_seconds() < REFRESH_COOLDOWN_SECONDS:
            return {"status": "SKIPPED_RECENTLY_READ"}
        self.last_refresh[service_id] = now()
        try:
            result = await self.refresh(service_id)
        except Exception as error:  # noqa: BLE001 - the notice is still recorded
            LOG.warning("Re-read for a notice failed (%s)", type(error).__name__)
            return {"status": "FAILED"}
        return {key: result.get(key) for key in ("status", "version", "changed", "change_id")}

    async def _preview(self, service_id, url, scope):
        """Read a same-domain "new terms" page and evaluate it against the current rule. Stores nothing but
        the result on the notice: no version, no claim, no approval, no task is touched."""
        try:
            final_url, content = await self.fetch(url, scope)
            if httpx.URL(final_url).host not in scope:        # the fetcher refuses off-domain redirects; check again
                raise FetchError("URL_NOT_ALLOWLISTED")
        except FetchError as problem:
            return {"url": url, "status": str(problem), "outcome": "UNREADABLE", "sender_verified": False}
        except (httpx.HTTPError, OSError, ValueError, TimeoutError):
            return {"url": url, "status": "FETCH_FAILED", "outcome": "UNREADABLE", "sender_verified": False}
        states = summarize(extract_claims(content))
        with self.db_factory() as db:
            requirement = current_requirements(db, db.get(Rule, self.registry.rule.id))
            service = db.get(Service, service_id)
            current = version_states(db, version_row(db, service_id, service.current_version)) if service else {}
            affected = self.affected(db, service_id)
        steps = requirement_steps(states, requirement.requirements["CONFIDENTIAL"]) if requirement else []
        meets = bool(steps) and all(step.result == "PASS" for step in steps)
        problems = [{"dimension": step.check, "topic": step.label, "result": step.result, "requires": step.expected,
                     "says": step.observed, "quotes": list(step.quotes)[:2]} for step in steps if step.result != "PASS"]
        changed = [{"dimension": name, "topic": LABELS[name], "now": _state_text(current.get(name)),
                    "new": _state_text(states.get(name))}
                   for name in DIMENSIONS if _state_text(current.get(name)) != _state_text(states.get(name))]
        return {"url": final_url, "status": "OK", "digest": hashlib.sha256(content.encode()).hexdigest(),
                "read_at": now().isoformat(), "rule_version": requirement.version if requirement else None,
                "outcome": "WOULD_MEET_RULE" if meets else "WOULD_HOLD", "problems": problems, "changed": changed,
                "affected": affected if not meets else [], "sender_verified": False,
                "retroactive": retroactive_quote(content),
                "note": "Preview only: this page was not stored as a version and changes no approval or task. "
                        "The sender of the email was not authenticated, so treat the linked page as unverified."}

    def affected(self, db, service_id):
        """Confidential work registered to go to this provider: who would wait if the new terms took effect."""
        people = {actor.id: actor for actor in self.registry.actors}
        result = []
        for workflow in [w for w in self.registry.workflows if w.provider == service_id]:
            documents = [db.get(LiveResource, rid) for rid in workflow.resources]
            confidential = [doc.title or doc.id for doc in documents if doc is not None and doc.classification == "CONFIDENTIAL"]
            if confidential:
                actor = people.get(workflow.actor)
                result.append({"workflow": workflow.id, "name": workflow.name, "actor": workflow.actor,
                               "actor_name": actor.name if actor else workflow.actor, "documents": confidential[:20]})
        return result

    # -------------------------------------------------- read models
    def view(self, db, row):
        service = db.get(Service, row.service_id) if row.service_id else None
        today = now().date()
        days = (row.effective_date - today).days if row.effective_date else None
        preview = row.preview or {}
        return {"id": row.id, "recorded_at": row.recorded_at, "received_at": row.received_at, "source": row.source,
                "submitted_by": row.submitted_by, "sender": row.sender, "sender_domain": row.sender_domain,
                "subject": row.subject, "status": row.status,
                "service": {"id": service.id, "name": service.name} if service else None,
                "effective_date": row.effective_date.isoformat() if row.effective_date else None,
                "effective_quote": row.effective_quote, "days_until": days, "links": row.links or [],
                "refresh": row.refresh, "preview": row.preview or None, "candidates": row.candidates or [],
                "summary": summary(service.name if service else None, row.effective_date, preview, row.status),
                "link": self.link("services", service.id) if service else None}

    def recent(self, db, limit=50):
        rows = db.scalars(select(VendorNotice).order_by(VendorNotice.recorded_at.desc()).limit(max(1, min(limit, 200))))
        return [self.view(db, row) for row in rows]

    def upcoming(self, db):
        """Matched notices whose effective date is today or later: the newest notice per provider and date."""
        today = now().date()
        rows = db.scalars(select(VendorNotice).where(VendorNotice.service_id.is_not(None), VendorNotice.effective_date >= today)
                          .order_by(VendorNotice.recorded_at.desc()))
        seen, items = set(), []
        for row in rows:
            key = (row.service_id, row.effective_date)
            if key in seen:
                continue
            seen.add(key)
            view = self.view(db, row)
            preview = row.preview or {}
            items.append({"notice_id": row.id, "service": view["service"], "effective_date": view["effective_date"],
                          "days_until": view["days_until"], "effective_quote": row.effective_quote,
                          "outcome": preview.get("outcome") or "NOT_PREVIEWED", "problems": preview.get("problems", []),
                          "changed": preview.get("changed", []), "affected": preview.get("affected", []),
                          "preview_url": preview.get("url"), "summary": view["summary"], "link": view["link"]})
        return sorted(items, key=lambda item: (item["effective_date"], item["service"]["name"] if item["service"] else ""))


def summary(name, effective, preview, status):
    """One deterministic sentence for people: built from the stored fields only."""
    if status == "AMBIGUOUS_SENDER":
        return "A notice from a domain shared by several watched services was recorded; it names none of them, so nothing was read."
    if status != "MATCHED" or not name:
        return "A notice from a sender that matches no watched service was recorded; nothing was read."
    when = f"From {effective.day} {effective.strftime('%B %Y')}" if effective else "From a date the notice doesn't state"
    outcome = preview.get("outcome")
    if outcome == "WOULD_HOLD":
        work = ", ".join(f"{item['actor_name']}'s {item['name']}" for item in preview.get("affected", [])[:3])
        reasons = "; ".join(f"{item['topic']}: {item['says']}" for item in preview.get("problems", [])[:3])
        held = f"would hold {work}" if work else "would not meet your rule (no confidential workflow goes there yet)"
        return f"{when}, {name}'s new terms {held}" + (f" ({reasons})." if reasons else ".")
    if outcome == "WOULD_MEET_RULE":
        return f"{when}, {name}'s new terms would still meet your rule."
    if outcome == "UNREADABLE":
        return f"{when}, {name}'s terms change; the linked new terms could not be read ({preview.get('status')})."
    return f"{when}, {name}'s terms change. Privora re-read the current terms; no new-terms page on {name}'s own site was linked."


def _key(url):
    try:
        parsed = httpx.URL(url)
    except httpx.InvalidURL:
        return None
    return (parsed.host or "").lower().removeprefix("www."), parsed.path.rstrip("/") or "/", parsed.query


def _host(url):
    try:
        return httpx.URL(url).host
    except httpx.InvalidURL:
        return None
