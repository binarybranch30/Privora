"""Read the instance's own read models, so integrations say exactly what the dashboard says.

The dashboard's endpoints (`/api/overview`, `/api/changes/{id}`, blast radius, audit export) are plain functions
inside `create_app`. Calling them in-process reuses their queries without copying them and without an HTTP hop.
Authentication belongs to the route, not the function, so every caller here is itself behind its own check.
"""
import asyncio
import inspect
import re
import unicodedata
from datetime import timedelta

from fastapi.routing import APIRoute
from sqlalchemy import func, select

from ..db import Change, Service, Version, now
from ..live_models import LiveResource, LiveReview
from ..models import Actor, Task, TaskEvent


class ReadModelMissing(RuntimeError):
    pass


class Endpoints:
    def __init__(self, app):
        self.app = app
        self.cache = {}

    def find(self, method, path):
        key = (method, path)
        if key not in self.cache:
            route = next((r for r in self.app.routes if isinstance(r, APIRoute) and r.path == path and method in r.methods), None)
            if route is None:
                raise ReadModelMissing(f"{method} {path} is not served by this instance")
            self.cache[key] = route.endpoint
        return self.cache[key]

    async def call(self, method, path, **kwargs):
        endpoint = self.find(method, path)
        if inspect.iscoroutinefunction(endpoint):
            return await endpoint(**kwargs)
        return await asyncio.to_thread(endpoint, **kwargs)  # FastAPI runs sync endpoints off the loop too

    async def get(self, path, **kwargs):
        return await self.call("GET", path, **kwargs)


def folded(text):
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", plain).strip()


def pick(name, options, label):
    """Match a spoken name to one option: exact, then word prefix, then substring (case and accents ignored)."""
    wanted = folded(name)
    if not wanted:
        return None, []
    exact = [o for o in options if folded(label(o)) == wanted]
    if exact:
        return exact[0], []
    starts = [o for o in options if any(word.startswith(wanted) for word in folded(label(o)).split()) or folded(label(o)).startswith(wanted)]
    found = starts or [o for o in options if wanted in folded(label(o))]
    if len(found) == 1:
        return found[0], []
    return None, found


def since(days):
    return now() - timedelta(days=days)


def reviews_since(db, start):
    """Approvals and withdrawals recorded since `start`, newest first, with the version digest they apply to."""
    rows = db.scalars(select(LiveReview).where(LiveReview.reviewed_at >= start).order_by(LiveReview.id.desc()))
    result = []
    for review in rows:
        service = db.get(Service, review.service_id)
        result.append({"service_id": review.service_id, "service": service.name if service else review.service_id,
                       "version": review.version, "action": "REVOKED" if review.applicability == "REVOKED" else "APPROVED",
                       "at": review.reviewed_at})
    return result


def changes_since(db, start):
    return list(db.scalars(select(Change).join(Service, Service.id == Change.service_id)
                           .where(Change.observed_at >= start, Change.previous_id.is_not(None), Service.enabled.is_(True))
                           .order_by(Change.id.desc())))


def held_by_service(db):
    rows = db.execute(select(Task.provider_id, func.count()).where(Task.status == "WAITING_POLICY").group_by(Task.provider_id))
    result = []
    for provider_id, count in rows:
        service = db.get(Service, provider_id)
        result.append({"service_id": provider_id, "service": service.name if service else provider_id, "held": count})
    return sorted(result, key=lambda item: -item["held"])


def held_groups(db, *, provider_id=None, limit=20):
    query = (select(Task.provider_id, Task.resource_id, Task.actor_id, Task.reason, func.count())
             .where(Task.status == "WAITING_POLICY")
             .group_by(Task.provider_id, Task.resource_id, Task.actor_id, Task.reason).order_by(func.count().desc()))
    if provider_id:
        query = query.where(Task.provider_id == provider_id)
    groups = []
    for service_id, resource_id, actor_id, reason, count in db.execute(query.limit(limit)):
        service, resource, actor = db.get(Service, service_id), db.get(LiveResource, resource_id), db.get(Actor, actor_id)
        groups.append({"service": service.name if service else service_id, "service_id": service_id,
                       "document": resource.title if resource else resource_id, "document_id": resource_id,
                       "agent": actor.display_name if actor else actor_id, "agent_id": actor_id,
                       "reason": reason, "held": count})
    return groups


def latest_trace(db, task_id):
    return db.scalar(select(TaskEvent).where(TaskEvent.task_id == task_id, TaskEvent.trace.is_not(None))
                     .order_by(TaskEvent.id.desc()).limit(1))


def version_digest(db, service_id, number):
    if number is None:
        return None
    row = db.scalar(select(Version).where(Version.service_id == service_id, Version.number == number))
    return row.digest if row else None
