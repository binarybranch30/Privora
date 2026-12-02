"""Request metrics for the observability dashboard (wHACKiest Brownie Challenge 3).

An ASGI middleware times every HTTP request this instance serves (dashboard API, MCP, health)
and records, in memory only: when it finished, the method, the matched route template (for
example `/api/tasks/{task_id}`, never the raw path, query string or body), the status code, the
duration and an anonymous client key. The key is an HMAC of the session cookie, bearer token or
client address under a random per-process key, cut to 16 hex characters: it lets the dashboard
count distinct active clients without storing anything that could be used to sign in.

Nothing here is written to the database and nothing changes a decision. The numbers start at
zero when the process starts. Requests to `/api/observability` itself (the dashboard polling this
page) are counted separately and left out of traffic, errors and latency, so watching the page
doesn't inflate what it shows; they still mark the viewer as active.
"""
import asyncio
import hashlib
import hmac
import math
import random
import secrets
import threading
import time
from collections import deque
from datetime import datetime, timezone

from starlette.routing import Match

SELF_ROUTE = "/api/observability"
SESSION_COOKIE = "privora_session"
HISTORY_MINUTES = 60          # per-minute buckets kept
ACTIVE_SECONDS = 300          # a client counts as active for 5 minutes after its last request
RECENT = 100                  # entries in the live request log
SAMPLES_PER_MINUTE = 5000     # latency samples kept per minute (reservoir sampling beyond that)
SAMPLES_PER_ROUTE = 1000      # latency samples kept per route per minute
MAX_ROUTES_PER_MINUTE = 200   # distinct route keys per minute; more fold into "(other)"
MAX_CLIENTS = 10000


def percentile(values, fraction):
    """Nearest-rank percentile of `values` (unsorted), or None when there are none."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(fraction * len(ordered)) - 1)]


def _iso(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def _round(value):
    return None if value is None else round(value, 1)


class _Stats:
    """Count, 4xx, 5xx and a bounded latency sample for one minute (overall or one route)."""
    __slots__ = ("requests", "client_errors", "server_errors", "total_ms", "samples", "cap")

    def __init__(self, cap):
        self.requests = self.client_errors = self.server_errors = 0
        self.total_ms = 0.0
        self.samples = []
        self.cap = cap

    def add(self, status, ms):
        self.requests += 1
        self.total_ms += ms
        if status >= 500:
            self.server_errors += 1
        elif status >= 400:
            self.client_errors += 1
        if len(self.samples) < self.cap:
            self.samples.append(ms)
        else:                                  # reservoir sampling keeps an unbiased sample for P95
            slot = random.randrange(self.requests)
            if slot < self.cap:
                self.samples[slot] = ms


class _Minute:
    __slots__ = ("minute", "overall", "routes", "self_polls")

    def __init__(self, minute):
        self.minute = minute
        self.overall = _Stats(SAMPLES_PER_MINUTE)
        self.routes = {}
        self.self_polls = 0


class RequestMetrics:
    """Thread-safe, bounded, in-memory request metrics for one instance."""

    def __init__(self, *, clock=time.time):
        self.clock = clock
        self.started = clock()
        self._key = secrets.token_bytes(32)
        self._lock = threading.Lock()
        self._minutes = deque()                # _Minute, oldest first
        self._last_minute = deque()            # finish times of counted requests in the last 60 s
        self._recent = deque(maxlen=RECENT)
        self._clients = {}                     # key -> (last seen, kind)
        self.lifetime = 0
        self.lifetime_self = 0

    # ------------------------------------------------------------ recording
    def client_key(self, kind, credential):
        digest = hmac.new(self._key, f"{kind}:{credential}".encode(), hashlib.sha256).hexdigest()
        return digest[:16]

    def record(self, *, method, route, status, ms, client_kind, client_key, at=None):
        at = self.clock() if at is None else at
        own = route == SELF_ROUTE
        with self._lock:
            if len(self._clients) < MAX_CLIENTS or client_key in self._clients:
                self._clients[client_key] = (at, client_kind)
            bucket = self._bucket(int(at // 60))
            if own:
                bucket.self_polls += 1
                self.lifetime_self += 1
                return
            self.lifetime += 1
            bucket.overall.add(status, ms)
            name = f"{method} {route}"
            if name not in bucket.routes and len(bucket.routes) >= MAX_ROUTES_PER_MINUTE:
                name = "(other)"
            bucket.routes.setdefault(name, _Stats(SAMPLES_PER_ROUTE)).add(status, ms)
            self._last_minute.append(at)
            if len(self._last_minute) > 200_000:
                self._last_minute.popleft()
            self._recent.append({"at": _iso(at), "method": method, "route": route, "status": status,
                                 "ms": round(ms, 1), "client": client_kind, "client_id": client_key[:6]})

    def _bucket(self, minute):
        if self._minutes and self._minutes[-1].minute == minute:
            return self._minutes[-1]
        if self._minutes and minute < self._minutes[-1].minute:      # a clock step backwards: find or skip
            for bucket in self._minutes:
                if bucket.minute == minute:
                    return bucket
            return _Minute(minute)
        bucket = _Minute(minute)
        self._minutes.append(bucket)
        while self._minutes and self._minutes[0].minute <= minute - HISTORY_MINUTES:
            self._minutes.popleft()
        return bucket

    # ------------------------------------------------------------- reading
    def snapshot(self, window_minutes=5):
        window_minutes = max(1, min(HISTORY_MINUTES, int(window_minutes)))
        at = self.clock()
        current = int(at // 60)
        with self._lock:
            while self._last_minute and self._last_minute[0] <= at - 60:
                self._last_minute.popleft()
            last_minute = len(self._last_minute)
            for key in [key for key, (seen, _) in self._clients.items() if seen <= at - ACTIVE_SECONDS]:
                del self._clients[key]
            by_kind = {}
            for _, kind in self._clients.values():
                by_kind[kind] = by_kind.get(kind, 0) + 1
            buckets = {bucket.minute: bucket for bucket in self._minutes if bucket.minute > current - HISTORY_MINUTES}
            series, window, routes, self_polls = [], _Stats(0), {}, 0
            for minute in range(current - HISTORY_MINUTES + 1, current + 1):
                bucket = buckets.get(minute)
                stats = bucket.overall if bucket else None
                series.append({
                    "minute": _iso(minute * 60), "requests": stats.requests if stats else 0,
                    "client_errors": stats.client_errors if stats else 0, "server_errors": stats.server_errors if stats else 0,
                    "avg_ms": _round(stats.total_ms / stats.requests) if stats and stats.requests else None,
                    "p95_ms": _round(percentile(stats.samples, 0.95)) if stats else None,
                })
                if bucket and minute > current - window_minutes:
                    self_polls += bucket.self_polls
                    _merge(window, stats)
                    for name, item in bucket.routes.items():
                        _merge(routes.setdefault(name, _Stats(0)), item)
            recent = list(reversed(self._recent))
            lifetime, lifetime_self = self.lifetime, self.lifetime_self
        failed = window.client_errors + window.server_errors
        return {
            "generated_at": _iso(at), "since": _iso(self.started), "window_minutes": window_minutes,
            "requests_last_minute": last_minute,
            "window": {
                "requests": window.requests, "failed": failed,
                "client_errors": window.client_errors, "server_errors": window.server_errors,
                "failure_rate": failed / window.requests if window.requests else 0.0,
                "error_rate": window.server_errors / window.requests if window.requests else 0.0,
                "avg_ms": _round(window.total_ms / window.requests) if window.requests else None,
                "p95_ms": _round(percentile(window.samples, 0.95)),
            },
            "active": {"window_seconds": ACTIVE_SECONDS, "clients": sum(by_kind.values()), "by_kind": by_kind},
            "series": series,
            "routes": sorted(({
                "route": name, "requests": item.requests, "client_errors": item.client_errors,
                "server_errors": item.server_errors, "avg_ms": _round(item.total_ms / item.requests),
                "p95_ms": _round(percentile(item.samples, 0.95)),
            } for name, item in routes.items()), key=lambda row: (-row["requests"], row["route"]))[:30],
            "recent": recent,
            "excluded": {"route": SELF_ROUTE, "requests": self_polls},
            "lifetime": {"requests": lifetime, "excluded": lifetime_self},
        }


def _merge(target, source):
    target.requests += source.requests
    target.client_errors += source.client_errors
    target.server_errors += source.server_errors
    target.total_ms += source.total_ms
    target.samples.extend(source.samples)


def route_template(app, scope):
    """The path template of the route this request matches, never the raw path."""
    partial = None
    for route in app.router.routes:
        match, _ = route.matches(scope)
        if match == Match.FULL:
            return _template(route)
        if match == Match.PARTIAL and partial is None:      # right path, wrong method (405)
            partial = route
    return _template(partial) if partial is not None else "(unmatched)"


def _template(route):
    path = getattr(route, "path", None) or "(unmatched)"
    return path + "/" if getattr(route, "routes", None) is not None and not path.endswith("/") else path   # a mount, e.g. /mcp/


def _client(metrics, scope, route):
    headers = {}
    for name, value in scope.get("headers") or ():
        if name in (b"authorization", b"cookie", b"x-forwarded-for"):
            headers[name] = value.decode("latin-1")
    auth = headers.get(b"authorization", "")
    if auth[:7].lower() == "bearer " and auth[7:].strip():
        kind = "agent" if route.startswith("/mcp") else "token"
        return kind, metrics.client_key(kind, auth[7:].strip())
    for part in headers.get(b"cookie", "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == SESSION_COOKIE and value:
            return "browser", metrics.client_key("browser", value)
    forwarded = headers.get(b"x-forwarded-for", "").split(",")[0].strip()
    address = forwarded or (scope.get("client") or ("unknown",))[0]
    return "anonymous", metrics.client_key("anonymous", address)


class RequestMetricsMiddleware:
    """Pure ASGI middleware: times each HTTP request to the end of its response and records it."""

    def __init__(self, app, *, metrics, routes):
        self.app = app
        self.metrics = metrics
        self.routes = routes          # the FastAPI app, for matching route templates

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        route = route_template(self.routes, scope)
        status = [None]

        async def capture(message):
            if message["type"] == "http.response.start":
                status[0] = message["status"]
            await send(message)

        start = time.perf_counter()
        try:
            await self.app(scope, receive, capture)
        except asyncio.CancelledError:
            if status[0] is None:
                status[0] = 499                   # the client went away before an answer; not a server error
            raise
        except BaseException:
            if status[0] is None:
                status[0] = 500
            raise
        finally:
            ms = (time.perf_counter() - start) * 1000
            kind, key = _client(self.metrics, scope, route)
            self.metrics.record(method=scope.get("method", "GET"), route=route, status=status[0] or 500, ms=ms,
                                client_kind=kind, client_key=key)
