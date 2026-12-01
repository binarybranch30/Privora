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


EVENT_TYPES = ("policy.changed", "policy.unreadable", "work.held", "work.released", "work.blocked", "review.needed",
               "review.approved", "approval.withdrawn", "rule.changed", "autopilot.blocked", "notice.received", "test")

__all__ = ["subscribe", "unsubscribe", "publish", "HUB", "EVENT_TYPES"]
