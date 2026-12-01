"""Event hub: typed, signed outgoing events for people and automations.

Optional and off by default (`LIVE_EVENT_HUB=on` in the workspace env file). When it is on, Privora
publishes one typed event for each thing a person or an automation would care about, to in-process
subscribers (`subscribe`) and to every webhook in `LIVE_WEBHOOKS` that asked for that type.

Events are *reports*, never inputs: they are built after the decision's transaction has committed,
publishing never blocks and never raises, and a slow or dead webhook can't delay or change a decision.
Event data carries ids, names, counts, policy quotes and dashboard links, never document contents.

Webhooks: `LIVE_WEBHOOKS=name|https://url|event1,event2|secret;name2|...` (`*` subscribes to every type).
Each POST body is compact JSON; `X-Privora-Signature: sha256=<hex HMAC-SHA256 of the body with the
webhook's secret>`, `X-Privora-Event: <type>` and `X-Privora-Event-Id: <id>` let the receiver verify it
and drop duplicates. A delivery is tried up to 3 times with backoff and recorded in the delivery log.
`LIVE_ALERT_WEBHOOK` keeps working as an unsigned `work.held` subscriber with its original body.
"""
import asyncio
import hashlib
import hmac
import inspect
import json
import logging
import re
import uuid
from collections import deque
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

import httpx
from sqlalchemy import DateTime, Integer, String, select
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, now

LOG = logging.getLogger(__name__)

EVENT_TYPES = ("policy.changed", "policy.unreadable", "work.held", "work.released", "work.blocked", "review.needed",
               "review.approved", "approval.withdrawn", "rule.changed", "autopilot.blocked", "notice.received", "test",
               # Keeping work moving (privora/continuity.py) and transition plans (privora/planning.py).
               "work.overdue", "work.fallback", "work.stopped", "work.briefing", "deletion.requested")
# Keys that could carry a document's text. Event data never needs them, so they are dropped wherever they appear.
FORBIDDEN_KEYS = frozenset({"content", "body", "document", "document_text", "previous_content", "payload", "sanitised"})
MAX_STRING = 600          # a policy quote or a summary sentence; never a document
MAX_LIST = 50
MAX_EVENT_BYTES = 32_000
QUEUE_LIMIT = 1000
CONCURRENCY = 8
TIMEOUT_SECONDS = 5
TRIES = 3
BACKOFF_SECONDS = (1.0, 4.0)
NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
LEGACY_NAME = "alert-webhook"


class IntegrationDelivery(Base):
    """One event sent to one webhook: what, where, how it went. Never the body or the URL."""
    __tablename__ = "integration_deliveries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    event_id: Mapped[str] = mapped_column(String(36), index=True)
    event: Mapped[str] = mapped_column(String(40))
    target: Mapped[str] = mapped_column(String(40), index=True)
    status: Mapped[str] = mapped_column(String(16))          # PENDING, DELIVERED, FAILED
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    http_status: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(String(200))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ------------------------------------------------------------------ configuration
def check_url(url, setting="LIVE_WEBHOOKS"):
    """HTTPS anywhere, or plain HTTP to this machine only."""
    try:
        parsed = httpx.URL(url)
    except httpx.InvalidURL:
        raise ValueError(f"{setting} has an invalid address") from None
    loopback = parsed.host in {"127.0.0.1", "localhost", "::1"}
    if parsed.scheme not in {"https", "http"} or (parsed.scheme == "http" and not loopback) or not parsed.host:
        raise ValueError(f"{setting} addresses must be https:// (or http:// on this machine)")
    return parsed


@dataclass(frozen=True)
class Webhook:
    name: str
    url: str = field(repr=False)          # may itself hold a secret (Slack, Teams): never shown or logged
    events: frozenset
    secret: str = field(default="", repr=False)
    legacy: bool = False                  # LIVE_ALERT_WEBHOOK: the original unsigned work_held message

    @property
    def host(self):
        return httpx.URL(self.url).host

    def wants(self, event_type):
        return event_type in self.events or ("*" in self.events and event_type != "test")


def parse_webhooks(spec):
    """Parse LIVE_WEBHOOKS. Raises ValueError with a message that never repeats a URL or secret."""
    hooks = []
    for number, entry in enumerate([item.strip() for item in (spec or "").split(";") if item.strip()], start=1):
        parts = [part.strip() for part in entry.split("|")]
        if len(parts) != 4:
            raise ValueError(f"LIVE_WEBHOOKS entry {number} must be name|https://url|event1,event2|secret")
        name, url, events, secret = parts
        if not NAME.fullmatch(name) or name == LEGACY_NAME:
            raise ValueError(f"LIVE_WEBHOOKS entry {number}: the name must be 1-40 lowercase letters, digits, - or _")
        check_url(url)
        wanted = frozenset(item.strip() for item in events.split(",") if item.strip())
        unknown = wanted - set(EVENT_TYPES) - {"*"}
        if not wanted or unknown:
            raise ValueError(f"LIVE_WEBHOOKS entry {number} ({name}): unknown event types {sorted(unknown)}")
        if len(secret) < 16:
            raise ValueError(f"LIVE_WEBHOOKS entry {number} ({name}): the signing secret must be at least 16 characters")
        hooks.append(Webhook(name, url, wanted, secret))
    names = [hook.name for hook in hooks]
    if len(names) != len(set(names)):
        raise ValueError("LIVE_WEBHOOKS names must be unique")
    return tuple(hooks)


# ------------------------------------------------------------------ envelope helpers
def encode(envelope):
    """Compact JSON, keys in order, non-ASCII as is. A receiver that re-serialises the parsed body the same
    way (JavaScript's JSON.stringify, for example) gets the same bytes, so the signature still verifies."""
    return json.dumps(envelope, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def sign(secret, body):
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def verify(secret, body, header):
    """Check an X-Privora-Signature header against a raw body. Constant-time."""
    return bool(secret and header) and hmac.compare_digest(sign(secret, body), header.strip())


def clean(value, depth=0):
    """Event data as plain JSON: no document-text keys, short strings, short lists, no floats that aren't finite."""
    if depth > 6:
        return None
    if isinstance(value, dict):
        return {str(key): clean(item, depth + 1) for key, item in value.items() if str(key).lower() not in FORBIDDEN_KEYS}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [clean(item, depth + 1) for item in list(value)[:MAX_LIST]]
    if isinstance(value, str):
        return value if len(value) <= MAX_STRING else value[:MAX_STRING - 1] + "…"
    if isinstance(value, bool) or value is None or isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if value == value and abs(value) != float("inf") else None
    if isinstance(value, datetime):
        return iso(value)
    return clean(str(value), depth + 1)


def iso(value):
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


# ------------------------------------------------------------------ module-level contract
_subscribers: list = []
_hub = None


def subscribe(handler: Callable[[dict], None]) -> None:
    """Receive every published envelope in-process. A sync handler runs in a worker thread and an async one
    as a task, so neither can block the gateway; anything it raises is logged and ignored."""
    if handler not in _subscribers:
        _subscribers.append(handler)


def unsubscribe(handler) -> None:
    if handler in _subscribers:
        _subscribers.remove(handler)


def publish(event_type: str, data: dict) -> None:
    """Publish an event through this process's hub. Never blocks and never raises into the caller."""
    hub = _hub
    if hub is None:
        return
    try:
        hub.publish(event_type, data)
    except Exception as error:  # noqa: BLE001 - publishing must never affect the caller
        LOG.warning("Event %s was not published (%s)", event_type, type(error).__name__)


def current():
    return _hub


# ------------------------------------------------------------------ the hub
class EventHub:
    def __init__(self, *, workspace, dashboard_url="", webhooks=(), db_factory=None, transport=None,
                 backoff=BACKOFF_SECONDS, timeout=TIMEOUT_SECONDS, tries=TRIES):
        self.workspace = workspace
        self.dashboard_url = (dashboard_url or "").rstrip("/")
        self.webhooks = {hook.name: hook for hook in webhooks}
        self.db_factory, self.transport = db_factory, transport
        self.backoff, self.timeout, self.tries = tuple(backoff), timeout, max(1, tries)
        self.subscribers: list = []           # this hub's own in-process subscribers (in addition to the module's)
        self.loop = None
        self.queue = None
        self.runner = None
        self.inflight: set = set()
        self.semaphore = None
        self.dropped = 0
        self._busy = False
        self.recent: deque = deque(maxlen=100)     # recent envelopes, for tests and diagnostics
        self.last: dict = {}                        # webhook name -> last delivery outcome (also in the database)

    # -------------------------------------------------- lifecycle
    def link(self, *parts):
        if not self.dashboard_url:
            return None
        return f"{self.dashboard_url}/#/{self.workspace}/" + "/".join(str(part) for part in parts)

    async def start(self):
        global _hub
        self.loop = asyncio.get_running_loop()
        self.queue = asyncio.Queue(maxsize=QUEUE_LIMIT)
        self.semaphore = asyncio.Semaphore(CONCURRENCY)
        self.runner = asyncio.create_task(self._run())
        _hub = self

    async def stop(self, timeout=6):
        global _hub
        if _hub is self:
            _hub = None
        try:
            await asyncio.wait_for(self.drain(), timeout=timeout)
        except (TimeoutError, asyncio.TimeoutError):
            LOG.warning("Event deliveries still running at shutdown were abandoned")
        if self.runner:
            self.runner.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await self.runner
        for task in list(self.inflight):
            task.cancel()
        self.loop = None

    async def drain(self):
        """Wait until every published event has been handed out and every delivery has finished."""
        while self.queue is not None:
            self._prune()
            if not (self.queue.qsize() or self.inflight or self._busy):
                return
            if self.inflight:
                await asyncio.gather(*list(self.inflight), return_exceptions=True)
            else:
                await asyncio.sleep(0.01)

    def _prune(self):
        """Forget finished deliveries before waiting on the rest.

        Each task removes itself through a done-callback, but that callback only runs on a later turn of the event
        loop. `asyncio.gather` over tasks that are *all* already finished returns a completed future, and awaiting it
        never yields to the loop. So if `drain` saw a task in the moment between finishing and its callback, it
        re-gathered it forever at 100% CPU and the callback never got its turn (CI hung about one run in three)."""
        self.inflight.difference_update([task for task in self.inflight if task.done()])

    # -------------------------------------------------- publishing
    def envelope(self, event_type, data, link=None):
        if event_type not in EVENT_TYPES:
            raise ValueError(f"Unknown event type {event_type!r}")
        if not isinstance(data, dict):
            raise TypeError("Event data must be a dict")
        data = clean(data)
        link = link if link is not None else data.pop("link", None)
        envelope = {"id": str(uuid.uuid4()), "type": event_type, "workspace": self.workspace,
                    "at": iso(now()), "data": data, "link": link}
        if len(encode(envelope)) > MAX_EVENT_BYTES:
            raise ValueError("Event data is too large")
        return envelope

    def publish(self, event_type, data, link=None):
        """Build the envelope now and hand it to the dispatcher. Returns the envelope, or None if it was dropped."""
        try:
            envelope = self.envelope(event_type, data, link)
        except (TypeError, ValueError) as error:
            LOG.warning("Event %s was not published (%s)", event_type, error)
            return None
        loop = self.loop
        if loop is None or loop.is_closed():
            return None
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            self._enqueue(envelope)
        else:
            loop.call_soon_threadsafe(self._enqueue, envelope)
        return envelope

    def _enqueue(self, envelope):
        try:
            self.queue.put_nowait(envelope)
            self.recent.append(envelope)
        except asyncio.QueueFull:
            self.dropped += 1
            LOG.warning("Event queue full: %s %s dropped", envelope["type"], envelope["id"])

    async def _run(self):
        while True:
            envelope = await self.queue.get()
            self._busy = True
            try:
                for handler in list(_subscribers) + list(self.subscribers):
                    self._spawn(self._call(handler, envelope))
                for hook in self.webhooks.values():
                    if hook.wants(envelope["type"]):
                        self._spawn(self.deliver(hook, envelope))
            finally:
                self._busy = False

    def _spawn(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.inflight.add(task)
        task.add_done_callback(self.inflight.discard)

    async def _call(self, handler, envelope):
        try:
            if inspect.iscoroutinefunction(handler):
                await handler(dict(envelope))
            else:
                await asyncio.to_thread(handler, dict(envelope))
        except Exception as error:  # noqa: BLE001 - a subscriber must never affect anything else
            LOG.warning("Event subscriber %s failed on %s (%s)", getattr(handler, "__name__", "handler"),
                        envelope["type"], type(error).__name__)

    # -------------------------------------------------- delivery
    def body_for(self, hook, envelope):
        if hook.legacy:
            # The original LIVE_ALERT_WEBHOOK message, unchanged for existing receivers.
            data = envelope["data"]
            return encode({"event": "work_held", "workspace": envelope["workspace"], "provider": data.get("provider"),
                           "change": data.get("change"), "held_tasks": data.get("held_tasks"),
                           "link": envelope["link"], "text": data.get("text")})
        return encode(envelope)

    async def deliver(self, hook, envelope):
        """POST one event to one webhook, up to `tries` times. Returns {"delivered", "status", "error", "attempts"}."""
        body = self.body_for(hook, envelope)
        headers = {"Content-Type": "application/json", "User-Agent": "Privora-Webhooks/1",
                   "X-Privora-Event": envelope["type"], "X-Privora-Event-Id": envelope["id"],
                   "X-Privora-Workspace": envelope["workspace"]}
        if hook.secret:
            headers["X-Privora-Signature"] = sign(hook.secret, body)
        record = await self._log_start(hook, envelope)
        result = {"delivered": False, "status": None, "error": None, "attempts": 0}
        async with self.semaphore:
            for attempt in range(1, self.tries + 1):
                result["attempts"] = attempt
                retry = False
                try:
                    async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport, trust_env=False,
                                                 follow_redirects=False) as client:
                        response = await client.post(hook.url, content=body,
                                                     headers=headers | {"X-Privora-Attempt": str(attempt)})
                    result["status"] = response.status_code
                    if 200 <= response.status_code < 300:
                        result["delivered"], result["error"] = True, None
                        break
                    result["error"] = f"HTTP {response.status_code}"
                    retry = response.status_code >= 500 or response.status_code in (408, 425, 429)
                except (httpx.TimeoutException, TimeoutError):
                    result["status"], result["error"], retry = None, "Timeout", True
                except httpx.HTTPError as error:
                    result["status"], result["error"], retry = None, type(error).__name__, True
                except Exception as error:  # noqa: BLE001 - never let a delivery escape
                    result["status"], result["error"], retry = None, type(error).__name__, False
                if not retry or attempt == self.tries:
                    break
                await asyncio.sleep(self.backoff[min(attempt - 1, len(self.backoff) - 1)] if self.backoff else 0)
        if not result["delivered"]:
            LOG.warning("Webhook %s: %s %s not delivered after %s attempt(s) (%s)", hook.name, envelope["type"],
                        envelope["id"], result["attempts"], result["error"])
        self.last[hook.name] = {"at": iso(now()), "status": "DELIVERED" if result["delivered"] else "FAILED",
                                "error": result["error"]}
        await self._log_finish(record, result)
        return result

    async def send_test(self, name):
        hook = self.webhooks.get(name)
        if hook is None:
            raise KeyError(name)
        envelope = self.envelope("test", {"text": f"Test event from Privora ({self.workspace}).", "target": name})
        self.recent.append(envelope)
        return await self.deliver(hook, envelope)

    # -------------------------------------------------- delivery log
    async def _log_start(self, hook, envelope):
        if self.db_factory is None:
            return None

        def write():
            with self.db_factory.begin() as db:
                row = IntegrationDelivery(event_id=envelope["id"], event=envelope["type"], target=hook.name,
                                          status="PENDING", attempts=0)
                db.add(row)
                db.flush()
                return row.id
        try:
            return await asyncio.to_thread(write)
        except Exception as error:  # noqa: BLE001 - the log must never stop a delivery
            LOG.warning("Delivery log write failed (%s)", type(error).__name__)
            return None

    async def _log_finish(self, record, result):
        if self.db_factory is None or record is None:
            return

        def write():
            with self.db_factory.begin() as db:
                row = db.get(IntegrationDelivery, record)
                if row is not None:
                    row.status = "DELIVERED" if result["delivered"] else "FAILED"
                    row.attempts, row.http_status = result["attempts"], result["status"]
                    row.error, row.finished_at = (result["error"] or None), now()
        try:
            await asyncio.to_thread(write)
        except Exception as error:  # noqa: BLE001
            LOG.warning("Delivery log write failed (%s)", type(error).__name__)


def delivery_rows(db, limit=50):
    rows = db.scalars(select(IntegrationDelivery).order_by(IntegrationDelivery.id.desc()).limit(max(1, min(limit, 200))))
    return [{"id": row.id, "at": iso(row.at), "event": row.event, "event_id": row.event_id, "target": row.target,
             "status": row.status, "http_status": row.http_status, "attempts": row.attempts, "error": row.error}
            for row in rows]


def last_delivery(db, name):
    row = db.scalar(select(IntegrationDelivery).where(IntegrationDelivery.target == name, IntegrationDelivery.status != "PENDING")
                    .order_by(IntegrationDelivery.id.desc()).limit(1))
    if row is None:
        return None
    return {"at": iso(row.finished_at or row.at), "status": row.status, "error": row.error}
