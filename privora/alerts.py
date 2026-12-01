"""Tell people when a policy change makes work wait.

Optional: set LIVE_ALERT_WEBHOOK in the workspace env file. When a change to a provider's terms first
holds work, Privora POSTs one short JSON message for that change. Sending is fire-and-forget with a
5-second timeout; a failing webhook is logged and never affects a decision or a task.

With the event hub on (`LIVE_EVENT_HUB=on`), the same message becomes the `work.held` event instead: it is
published through `privora.events` (signed, retried and logged), and LIVE_ALERT_WEBHOOK is one of its subscribers.
"""
import asyncio
import logging

import httpx
from sqlalchemy import func, select

from .claims import LABELS, describe
from .db import Change, Service, Version
from .models import Task

LOG = logging.getLogger(__name__)
TIMEOUT_SECONDS = 5


def check_webhook_url(url):
    """HTTPS anywhere, or plain HTTP to this machine only."""
    parsed = httpx.URL(url)
    loopback = parsed.host in {"127.0.0.1", "localhost", "::1"}
    if parsed.scheme not in {"https", "http"} or (parsed.scheme == "http" and not loopback) or not parsed.host:
        raise ValueError("LIVE_ALERT_WEBHOOK must be an https:// address (or http:// on this machine)")


def state_text(dimension, state):
    if not state:
        return "not stated"
    if state.get("value") is not None:
        return describe(dimension, state["value"])
    return "unclear wording" if state.get("status") == "AMBIGUOUS" else "not stated"


class HoldAlerts:
    def __init__(self, url, *, workspace, dashboard_url, transport=None, publish=None):
        self.url, self.workspace, self.transport = url, workspace, transport
        self.publish = publish          # event hub hook: called with the message instead of POSTing it
        self.dashboard_url = dashboard_url.rstrip("/")
        self.sent = set()
        self.sending = set()

    def prime(self, db):
        """After a restart, don't announce changes that were already holding work."""
        self.sent |= set(db.scalars(select(Task.policy_change_id).where(Task.status == "WAITING_POLICY",
                                                                         Task.policy_change_id.is_not(None)).distinct()))

    def notify(self, db, change_ids):
        """Announce each policy change that is now holding work, once per change."""
        for change_id in sorted(set(change_ids) - self.sent):
            message = self.message(db, change_id)
            if message is None:
                continue
            self.sent.add(change_id)
            if self.publish is not None:
                try:
                    self.publish(message)
                except Exception as error:  # noqa: BLE001 - an alert must never affect decisions
                    LOG.warning("Hold event for change %s was not published (%s)", change_id, type(error).__name__)
                continue
            try:
                task = asyncio.get_running_loop().create_task(self.post(message))
            except RuntimeError:  # no event loop (a synchronous caller): nothing to send from
                continue
            self.sending.add(task)
            task.add_done_callback(self.sending.discard)

    def message(self, db, change_id):
        change = db.get(Change, change_id)
        # Only a real change in the terms that withdrew approval; not a first reading, an outage or a revocation.
        if change is None or change.previous_id is None or change.enforcement == "APPROVED":
            return None
        held = db.scalar(select(func.count()).select_from(Task).where(Task.policy_change_id == change_id,
                                                                       Task.status == "WAITING_POLICY"))
        if not held:
            return None
        service = db.get(Service, change.service_id)
        version, previous = db.get(Version, change.version_id), db.get(Version, change.previous_id)
        changed = [{"topic": LABELS.get(item["dimension"], item["dimension"]),
                    "before": state_text(item["dimension"], item.get("before")),
                    "after": state_text(item["dimension"], item.get("after"))} for item in change.clauses or []]
        name = service.name if service else change.service_id
        summary = "; ".join(f"{item['topic']}: {item['before']} → {item['after']}" for item in changed) or "its terms changed"
        link = f"{self.dashboard_url}/#/{self.workspace}/changes/{change_id}"
        return {
            "event": "work_held", "workspace": self.workspace,
            "provider": {"id": change.service_id, "name": name},
            "change": {"id": change_id, "version": version.number if version else None,
                       "previous_version": previous.number if previous else None, "relevance": change.relevance,
                       "reason": change.reason, "what_changed": changed},
            "held_tasks": held, "link": link,
            "text": f"Privora is holding {held} confidential task{'s' if held != 1 else ''} for {name}. {summary}. Review: {link}",
        }

    async def post(self, message):
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, transport=self.transport) as client:
                response = await client.post(self.url, json=message)
            if response.status_code >= 400:
                LOG.warning("Hold alert for change %s was refused (HTTP %s)", message["change"]["id"], response.status_code)
        except Exception as error:  # noqa: BLE001 - an alert must never affect decisions
            LOG.warning("Hold alert for change %s failed (%s)", message["change"]["id"], type(error).__name__)

    async def drain(self):
        """Wait for alerts in flight (tests and shutdown)."""
        # Forget finished tasks first: gathering only finished ones never yields, so their own discard callbacks
        # would never run and this loop would spin forever (see EventHub._prune).
        while True:
            self.sending.difference_update([task for task in self.sending if task.done()])
            if not self.sending:
                return
            await asyncio.gather(*list(self.sending), return_exceptions=True)
