"""The event hub, or a stand-in with the same API until it is merged.

The Integrations A lane owns `privora/events.py` (typed events: `policy.changed`, `work.held`, ...). This lane only
subscribes. When that module exists its `subscribe`/`publish` are used; otherwise a local registry with the same two
functions keeps this package working (and lets tests deliver events by hand).

A handler receives `{"id", "type", "workspace", "at", "data", "link"}`. Handlers here are synchronous and only enqueue.
"""
import inspect
import logging

LOG = logging.getLogger(__name__)

try:  # pragma: no cover - depends on whether the hub has been merged
    from privora.events import publish, subscribe  # type: ignore[import-not-found]
    HUB = True
    try:
        from privora.events import unsubscribe  # type: ignore[import-not-found]
    except ImportError:
        unsubscribe = None
except ImportError:
    HUB = False
    _handlers: list = []

    def subscribe(handler):
        """Register a handler for every event."""
        if handler not in _handlers:
            _handlers.append(handler)
        return handler

    def unsubscribe(handler):
        if handler in _handlers:
            _handlers.remove(handler)

    def publish(event):
        """Deliver one event dict to every handler. A failing handler never stops the others."""
        for handler in list(_handlers):
            try:
                result = handler(event)
                if inspect.iscoroutine(result):
                    result.close()  # the stand-in has no loop to run it on; real handlers here are synchronous
            except Exception as error:  # noqa: BLE001 - one subscriber must not break another
                LOG.warning("Event handler failed (%s)", type(error).__name__)


def normalise(event):
    """The event's data with flat fields this package reads, whatever shape the hub published.

    The hub (privora/automation.py) nests ids: `change: {id, ...}`, `service`/`provider`: `{id, name}`, and counts
    as `blocked`, `released` or `held_tasks`. This returns a copy of the data that also has `change_id`,
    `service_id`, `service` (a name), `provider_id` and `count`, so consumers don't depend on the nesting.
    """
    data = dict(event.get("data") or {})
    change = data.get("change")
    if not isinstance(data.get("change_id"), int) and isinstance(change, dict) and isinstance(change.get("id"), int):
        data["change_id"] = change["id"]
    for key in ("service", "provider"):
        value = data.get(key)
        if isinstance(value, dict):
            data.setdefault(f"{key}_id", value.get("id"))
            data[key] = value.get("name") or value.get("id")
    if data.get("service_id") is None and data.get("provider_id") is not None:
        data["service_id"] = data["provider_id"]
    if not isinstance(data.get("count"), int):
        for key in ("blocked", "released", "held_tasks", "held", "overdue", "redacted", "stopped"):
            if isinstance(data.get(key), int):
                data["count"] = data[key]
                break
            if isinstance(data.get(key), list):
                data["count"] = len(data[key])
                break
    return data


EVENT_TYPES = ("policy.changed", "policy.unreadable", "work.held", "work.released", "work.blocked", "review.needed",
               "review.approved", "approval.withdrawn", "rule.changed", "autopilot.blocked", "notice.received", "test",
               "work.overdue", "work.fallback", "work.stopped", "work.briefing", "deletion.requested")
# Events that need a person's attention: posted to Slack and emailed as they are, using the event's own sentence.
ATTENTION = ("work.overdue", "work.fallback", "work.stopped", "work.briefing")

__all__ = ["subscribe", "unsubscribe", "publish", "normalise", "HUB", "EVENT_TYPES", "ATTENTION"]
