"""Durable task pipeline: admit, hold, resume and deliver work through the gateway.

Every task is evaluated by the deterministic engine immediately before its body is read.
A task that is not authorized waits (WAITING_POLICY) with its reason instead of failing,
and resumes when authorization returns. A delivery whose outcome is uncertain after a
crash is never resent.
"""
import asyncio
import logging
import os
import sys
from contextlib import AsyncExitStack
from datetime import timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from .continuity import BusinessHours, briefing, due_briefing, has_event, held_since, redact_for_fallback
from .db import Change, Receipt, Rule, Service, Version, now
from .engine import evaluate_transfer
from .live_connector import github_text
from .live_models import LiveResource, LiveSource
from .mcp_common import invoke
from .models import Actor, Task, TaskEvent, Workflow, WorkloadSession
from .policy_state import current_requirements, version_states
from .registry import vault_root

LOG = logging.getLogger(__name__)
ACTIVE = ("QUEUED", "RUNNING", "WAITING_POLICY")
FINAL = ("DELIVERED", "BLOCKED", "EXPIRED", "INTERRUPTED", "FAILED", "CANCELLED")
MAX_ATTEMPTS = 3
DELIVERY_SECONDS = 30
# A real API receiver may take up to its own 30 s timeout, then fall back locally; leave room for both.
REMOTE_DELIVERY_SECONDS = 75
PING_SECONDS = 5
# A held task moves to another provider at most this many times (only with workspace.reroute on).
MAX_REROUTES = 3
PROXY_VARIABLES = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "NO_PROXY", "no_proxy", "SSL_CERT_FILE")


class TaskError(ValueError):
    pass


def aware(value):
    return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


def fresh(service, source, seconds):
    """Whether decisions may rely on the last successful read of the terms.

    A failed read does not stop work on its own: the version read last keeps deciding for up to
    `seconds` (the workspace's stale_seconds grace period). After that, confidential work waits
    until the terms can be read again."""
    if not source or service.last_checked is None:
        return False
    return (now() - aware(service.last_checked)).total_seconds() <= seconds


def monitoring_note(service, source):
    """How the terms behind a decision were observed, for the trace."""
    if service is None or service.last_checked is None:
        return "never read"
    minutes = int((now() - aware(service.last_checked)).total_seconds() // 60)
    age = "just now" if minutes < 1 else f"{minutes} min ago" if minutes < 120 else f"{minutes // 60} h ago"
    note = f"version {service.current_version}, read {age}"
    if source is not None and source.fetch_status not in {"OK", "PENDING"}:
        note += f"; latest read failed ({source.fetch_status.replace('_', ' ').lower()}), using the last version read"
    return note


def latest_change_id(db, service):
    if service is None or service.current_version is None:
        return None
    return db.scalar(select(Change.id).join(Version, Change.version_id == Version.id)
                     .where(Version.service_id == service.id, Version.number == service.current_version))


def evaluate(db, registry, *, provider_id, resource):
    """Evaluate one (provider, resource) pair. Returns (decision, context)."""
    provider = db.get(Service, provider_id)
    rule = db.get(Rule, registry.rule.id)
    requirement = current_requirements(db, rule)
    stale = registry.workspace.stale_seconds
    provider_source = db.get(LiveSource, provider_id)
    current = db.scalar(select(Version).where(Version.service_id == provider_id, Version.number == provider.current_version)) if provider else None
    source = db.get(Service, resource.service_id)
    source_ok = bool(source and source.enabled)
    source_feed = db.get(LiveSource, resource.service_id)
    if source_ok and source_feed and resource.classification == "CONFIDENTIAL":
        source_ok = fresh(source, source_feed, stale) and source.approved_version == source.current_version
    decision = evaluate_transfer(
        classification=resource.classification, provider=provider,
        provider_fresh=bool(provider and fresh(provider, provider_source, stale)),
        monitoring=monitoring_note(provider, provider_source),
        states=version_states(db, current), requirements=requirement.requirements if requirement else {},
        source=source, source_ok=source_ok,
    )
    change_id = latest_change_id(db, provider) if decision.decision == "REVIEW_REQUIRED" else None
    return decision, {"policy_version": provider.current_version if provider else None,
                      "rule_version": requirement.version if requirement else None, "change_id": change_id}


def alternative_for(db, registry, *, workflow_id, current_provider, resource, cache=None):
    """The first provider configured for this workflow, other than the current one, that the engine allows now.

    Candidates come only from the registry: the workflow's own provider, then its `alternatives` in order. Each is
    decided by the same evaluate() as any transfer, so an unlisted, unapproved, stale or disabled provider never
    qualifies. Returns (provider_id, decision, ctx) or None. Read-only."""
    if not registry.workspace.reroute or resource is None or resource.classification != "CONFIDENTIAL":
        return None
    config = registry.workflow(workflow_id)
    if config is None or not config.alternatives:
        return None
    for candidate in (config.provider, *config.alternatives):
        if candidate == current_provider or registry.provider(candidate) is None:
            continue
        key = (candidate, resource.service_id, resource.classification)
        if cache is not None and key in cache:
            decision, ctx = cache[key]
        else:
            decision, ctx = evaluate(db, registry, provider_id=candidate, resource=resource)
            if cache is not None:
                cache[key] = (decision, ctx)
        if decision.decision == "ALLOW":
            return candidate, decision, ctx
    return None


class StdioPool:
    """Long-lived MCP stdio sessions to the vault and receivers, restarted on failure.

    Each session lives in its own owner task, because anyio requires a stdio client to be
    opened and closed by the same task.
    """

    def __init__(self):
        self.sessions = {}

    async def get(self, key, args, env):
        if key in self.sessions:
            if not self.sessions[key][2].done():
                return self.sessions[key][0]
            await self.drop(key)   # the subprocess ended while idle: start a new session
        ready = asyncio.get_running_loop().create_future()
        stop = asyncio.Event()

        async def own():
            try:
                async with AsyncExitStack() as stack:
                    read, write = await stack.enter_async_context(stdio_client(StdioServerParameters(
                        command=sys.executable, args=args, env=env)))
                    session = await stack.enter_async_context(ClientSession(read, write))
                    await session.initialize()
                    ready.set_result(session)
                    await stop.wait()
            except BaseException as error:  # noqa: BLE001 - surfaced to the caller through the future
                if not ready.done():
                    ready.set_exception(error if isinstance(error, Exception) else RuntimeError("session cancelled"))

        owner = asyncio.create_task(own())
        session = await ready
        self.sessions[key] = (session, stop, owner)
        return session

    async def drop(self, key):
        entry = self.sessions.pop(key, None)
        if entry:
            entry[1].set()
            try:
                await asyncio.wait_for(entry[2], timeout=5)
            except (Exception, asyncio.CancelledError):  # noqa: BLE001 - a dead subprocess has nothing left to close
                entry[2].cancel()

    async def close(self):
        for key in list(self.sessions):
            await self.drop(key)


class TaskQueue:
    def __init__(self, registry, settings, db_factory, lock, *, pool=None, read_github=github_text):
        self.registry, self.settings, self.db_factory, self.lock = registry, settings, db_factory, lock
        self.pool = pool or StdioPool()
        self.read_github = read_github
        self.last_provider = None
        self.wake = asyncio.Event()
        self.alerts = None              # optional HoldAlerts, told about policy changes that hold work
        self.held_changes = set()
        self.hours = BusinessHours(registry.workspace)
        self.briefing = None            # optional callback(summary) at each business-hours opening
        self.briefed_on = None

    # ----------------------------------------------------------- submission
    def submit(self, actor_id, workflow_id, resource_id, client_task_id, session_id=None):
        try:
            return self._submit(actor_id, workflow_id, resource_id, client_task_id, session_id)
        except IntegrityError:
            # A simultaneous submit with the same client task ID inserted first: return that task.
            with self.db_factory.begin() as db:
                existing = self._existing(db, actor_id, workflow_id, resource_id, client_task_id)
                if existing is None:
                    raise
                return existing

    def _registered(self, db, actor_id, workflow_id, resource_id):
        """The workflow and resource, if this actor may submit that resource to that workflow."""
        actor = db.get(Actor, actor_id)
        workflow = db.get(Workflow, workflow_id)
        if not actor or not actor.enabled:
            raise TaskError("Unknown or disabled actor")
        if not workflow or not workflow.enabled or workflow.actor_id != actor_id:
            raise TaskError("Workflow not available to this actor")
        if resource_id not in workflow.resource_ids or not db.get(LiveResource, resource_id):
            raise TaskError("Resource is not registered for this workflow")
        return workflow, db.get(LiveResource, resource_id)

    def check(self, actor_id, workflow_id, resource_id):
        """What the engine would decide for this request right now. Read-only: no task, event or transfer.

        Uses the same evaluation as the worker, so the answer can only differ from the real decision
        if the provider's terms, an approval or the rule change before the task is processed.
        """
        with self.db_factory() as db:
            workflow, resource = self._registered(db, actor_id, workflow_id, resource_id)
            decision, ctx = evaluate(db, self.registry, provider_id=workflow.provider_id, resource=resource)
            provider = db.get(Service, workflow.provider_id)
            alternative = (alternative_for(db, self.registry, workflow_id=workflow.id, current_provider=workflow.provider_id,
                                           resource=resource) if decision.decision == "REVIEW_REQUIRED" else None)
            return {
                "workflow": workflow.id,
                "resource": {"id": resource.id, "title": resource.title, "classification": resource.classification},
                "provider": {"id": workflow.provider_id, "name": provider.name if provider else workflow.provider_id},
                "decision": decision.decision,
                "outcome": {"ALLOW": "WOULD_SEND", "REVIEW_REQUIRED": "WOULD_WAIT", "BLOCK": "WOULD_BLOCK"}[decision.decision],
                "reason": decision.reason,
                "policy_version": ctx["policy_version"], "rule_version": ctx["rule_version"],
                "trace": decision.trace_dicts(),
                # With rerouting on: the pre-approved alternative a held task would move to now, if any.
                "would_reroute_to": ({"id": alternative[0], "name": getattr(db.get(Service, alternative[0]), "name", alternative[0])}
                                     if alternative else None),
                "advisory": "Nothing was sent and no task was created. submit_task makes the real decision when "
                            "the task is processed; the provider's terms, an approval or the rule can change in between.",
            }

    def _existing(self, db, actor_id, workflow_id, resource_id, client_task_id):
        existing = db.scalar(select(Task).where(Task.actor_id == actor_id, Task.client_task_id == client_task_id))
        if existing is None:
            return None
        if (existing.workflow_id, existing.resource_id) != (workflow_id, resource_id):
            raise TaskError("This client task ID was already used for a different request")
        return task_view(db, existing, self.registry)

    def _submit(self, actor_id, workflow_id, resource_id, client_task_id, session_id):
        with self.db_factory.begin() as db:
            existing = self._existing(db, actor_id, workflow_id, resource_id, client_task_id)
            if existing:
                return existing
            workflow, resource = self._registered(db, actor_id, workflow_id, resource_id)
            created = now()
            task = Task(id=str(uuid4()), actor_id=actor_id, client_task_id=client_task_id, workflow_id=workflow_id,
                        resource_id=resource_id, provider_id=workflow.provider_id, classification=resource.classification,
                        status="QUEUED", session_id=session_id, created_at=created, updated_at=created,
                        expires_at=created + timedelta(minutes=self.registry.workspace.task_ttl_minutes))
            db.add(task)
            db.flush()
            db.add(TaskEvent(task_id=task.id, status="QUEUED", at=created))
            view = task_view(db, task, self.registry)
        self.wake.set()
        return view

    def cancel(self, task_id, reason="CANCELLED_BY_REVIEWER"):
        with self.db_factory.begin() as db:
            task = db.get(Task, task_id)
            if not task or task.status not in ("QUEUED", "WAITING_POLICY"):
                raise TaskError("Only queued or waiting tasks can be cancelled")
            self._move(db, task, "CANCELLED", reason=reason)

    # ---------------------------------------------------------- processing
    def _move(self, db, task, status, *, decision=None, ctx=None, reason=None, trace=None, event=None):
        task.status, task.updated_at = status, now()
        if decision is not None:
            task.decision, task.reason = decision.decision, decision.reason
            trace = decision.trace_dicts()
        if reason is not None:
            task.reason = reason
        if ctx:
            task.policy_version, task.rule_version = ctx["policy_version"], ctx["rule_version"]
            task.policy_change_id = ctx["change_id"]
        if status == "WAITING_POLICY" and task.policy_change_id is not None:
            self.held_changes.add(task.policy_change_id)
        db.add(TaskEvent(task_id=task.id, status=event or status, decision=task.decision, reason=task.reason,
                         policy_change_id=task.policy_change_id, policy_version=task.policy_version,
                         rule_version=task.rule_version, trace=trace))

    def _reroute(self, db, task, resource, cache=None):
        """Move a held task to a pre-approved alternative the rule allows now. Returns True when moved.

        Only a task that is waiting and has no receipt moves: work that reached a receiver, or whose delivery
        outcome is uncertain, never does. The move rewrites this one task row in the caller's transaction, so a
        restart can't repeat or duplicate it. The REROUTED event names both providers and why."""
        if task.status != "WAITING_POLICY" or db.get(Receipt, task.id) is not None:
            return False
        moves = db.scalar(select(func.count()).select_from(TaskEvent).where(TaskEvent.task_id == task.id,
                                                                            TaskEvent.status == "REROUTED"))
        if moves >= MAX_REROUTES:
            return False
        found = alternative_for(db, self.registry, workflow_id=task.workflow_id, current_provider=task.provider_id,
                                resource=resource, cache=cache)
        if found is None:
            return False
        target, decision, ctx = found
        origin, held_reason, change_id = task.provider_id, task.reason, task.policy_change_id
        names = {key: (db.get(Service, key).name if db.get(Service, key) else key) for key in (origin, target)}
        step = {"check": "reroute", "label": "Rerouted to a pre-approved alternative", "result": "INFO",
                "expected": "an alternative listed for this workflow that the rule allows now",
                "observed": f"{names[origin]} → {names[target]}: {names[origin]} is held ({held_reason})",
                "quotes": [], "from": origin, "to": target, "held_reason": held_reason}
        task.provider_id = target
        task.status, task.updated_at = "QUEUED", now()
        task.decision, task.reason = decision.decision, "REROUTED"
        task.policy_version, task.rule_version = ctx["policy_version"], ctx["rule_version"]
        # The change that held the task stays on it until the alternative's own decision replaces it.
        db.add(TaskEvent(task_id=task.id, status="REROUTED", decision=decision.decision, reason="REROUTED",
                         policy_change_id=change_id, policy_version=ctx["policy_version"],
                         rule_version=ctx["rule_version"], trace=[step] + decision.trace_dicts()))
        LOG.info("Task %s rerouted from %s to %s (%s)", task.id, origin, target, held_reason)
        return True

    def _next_queued(self, db):
        providers = list(db.scalars(select(Task.provider_id).where(Task.status == "QUEUED").distinct().order_by(Task.provider_id)))
        if not providers:
            return None
        later = [item for item in providers if self.last_provider is None or item > self.last_provider]
        provider = (later or providers)[0]
        self.last_provider = provider
        return db.scalar(select(Task).where(Task.status == "QUEUED", Task.provider_id == provider)
                         .order_by(Task.created_at).limit(1).with_for_update())

    def announce_holds(self):
        """Tell the alerts hook about policy changes that held work. Never affects the tasks themselves."""
        changes, self.held_changes = self.held_changes, set()
        if not changes or self.alerts is None:
            return
        try:
            with self.db_factory() as db:
                self.alerts.notify(db, changes)
        except Exception as error:  # noqa: BLE001 - alerting must not break the worker
            LOG.warning("Hold alert check failed (%s)", type(error).__name__)

    async def process_next(self):
        try:
            return await self._process_next()
        finally:
            self.announce_holds()

    async def _process_next(self):
        async with self.lock:
            with self.db_factory.begin() as db:
                task = self._next_queued(db)
                if task is None:
                    return False
                if self._expired(db, task):
                    return True
                resource = db.get(LiveResource, task.resource_id)
                redacted = task.fallback == "REDACTED"
                decision, ctx = evaluate(db, self.registry, provider_id=task.provider_id,
                                         resource=as_public(resource) if redacted else resource)
                if redacted and decision.decision != "ALLOW":
                    # The provider no longer takes even public data: wait like any held task, and don't try again.
                    task.fallback = None
                    self._move(db, task, "WAITING_POLICY", decision=decision, ctx=ctx, event="FALLBACK_REFUSED")
                    return True
                if decision.decision == "BLOCK":
                    self._move(db, task, "BLOCKED", decision=decision, ctx=ctx)
                    return True
                if decision.decision == "REVIEW_REQUIRED":
                    self._move(db, task, "WAITING_POLICY", decision=decision, ctx=ctx)
                    self._reroute(db, task, resource)
                    return True
                task.attempts += 1
                self._move(db, task, "RUNNING", decision=decision, ctx=ctx, event="ADMITTED")
                job = {"id": task.id, "provider": task.provider_id, "attempts": task.attempts,
                       "processor": db.get(Workflow, task.workflow_id).processor,
                       "resource": {"kind": resource.source_kind, "source": resource.service_id, "repository": resource.repository,
                                    "path": resource.path, "commit": resource.commit}, "redact": redacted}
            sent = False
            redaction = None
            try:
                async with asyncio.timeout(self.delivery_timeout(job["provider"])):
                    body = await self.read(job["resource"])
                    if job["redact"]:
                        ok, body, redaction = redact_for_fallback(body)
                        if not ok:
                            with self.db_factory.begin() as db:
                                task = db.get(Task, job["id"])
                                task.fallback = None
                                self._move(db, task, "WAITING_POLICY", reason="FALLBACK_NEEDS_REVIEW", event="FALLBACK_REFUSED",
                                           trace=[redaction_step(redaction, sent=False)])
                            return True
                    receiver = await self.receiver(job["provider"])
                    # A receiver that died while idle fails here, before any of this task is sent.
                    async with asyncio.timeout(PING_SECONDS):
                        await receiver.send_ping()
                    sent = True
                    receipt = await invoke(receiver, "process", {"content": body, "request_id": job["id"], "processor": job["processor"]})
                if receipt.get("request_id") != job["id"]:
                    raise ValueError("Receipt does not match the request")
            except Exception as error:  # noqa: BLE001 - every failure is recorded on the task
                LOG.warning("Task %s delivery failed (%s)", job["id"], type(error).__name__)
                await self.pool.drop(f"receiver:{job['provider']}")
                with self.db_factory.begin() as db:
                    task = db.get(Task, job["id"])
                    if sent and not db.get(Receipt, job["id"]):
                        self._move(db, task, "INTERRUPTED", reason="DELIVERY_OUTCOME_UNKNOWN")
                    elif sent:
                        self._delivered(db, task)
                    elif job["attempts"] < MAX_ATTEMPTS:
                        self._move(db, task, "QUEUED", reason="SOURCE_OR_RECEIVER_RETRY")
                    else:
                        self._move(db, task, "FAILED", reason="SOURCE_OR_RECEIVER_UNAVAILABLE")
                return True
            with self.db_factory.begin() as db:
                task = db.get(Task, job["id"])
                if redaction is not None:
                    db.add(TaskEvent(task_id=task.id, status="REDACTED", reason="REDACTED_FALLBACK",
                                     policy_version=task.policy_version, rule_version=task.rule_version,
                                     trace=[redaction_step(redaction, sent=True)]))
                self._delivered(db, task)
        return True

    def _delivered(self, db, task):
        task.delivered_at = now()
        self._move(db, task, "DELIVERED", reason=task.reason)

    async def read(self, resource):
        if resource["kind"] == "VAULT":
            source = self.registry.source(resource["source"])
            root = str(vault_root(self.registry, source).resolve())
            vault = await self.pool.get(f"vault:{source.id}", ["-m", "privora.vault", "--root", root], {})
            try:
                document = await invoke(vault, "get_document", {"path": resource["path"], "sha1": resource["commit"]})
            except Exception:
                await self.pool.drop(f"vault:{source.id}")
                raise
            return document["text"]
        return await self.read_github(self.settings, resource["repository"], resource["path"], resource["commit"])

    async def receiver(self, provider_id):
        provider = self.registry.provider(provider_id)
        args = ["-m", "privora.downstream", "analyzer", "--receiver", provider_id, "--processors", ",".join(provider.processors)]
        env = {"DATABASE_URL": self.settings.database_url}
        if provider.receiver == "anthropic":
            # Only this receiver gets the key. Without one it falls back to the local stand-in and says so.
            args += ["--remote", "anthropic"]
            env |= {"ANTHROPIC_API_KEY": self.settings.anthropic_api_key, "ANTHROPIC_MODEL": self.settings.anthropic_model}
            env |= {name: os.environ[name] for name in PROXY_VARIABLES if os.environ.get(name)}
        return await self.pool.get(f"receiver:{provider_id}", args, env)

    def delivery_timeout(self, provider_id):
        provider = self.registry.provider(provider_id)
        return REMOTE_DELIVERY_SECONDS if provider is not None and provider.receiver != "local" else DELIVERY_SECONDS

    def reconcile_waiting(self):
        """Re-evaluate held tasks. Resume the ones that are now authorized; expire old ones."""
        try:
            return self._reconcile_waiting()
        finally:
            self.announce_holds()

    def _reconcile_waiting(self):
        resumed = 0
        with self.db_factory.begin() as db:
            cache = {}
            for task in db.scalars(select(Task).where(Task.status == "WAITING_POLICY").order_by(Task.created_at).limit(1000)):
                if self._expired(db, task):
                    continue
                resource = db.get(LiveResource, task.resource_id)
                key = (task.provider_id, resource.service_id, resource.classification)
                if key not in cache:
                    cache[key] = evaluate(db, self.registry, provider_id=task.provider_id, resource=resource)
                decision, ctx = cache[key]
                if decision.decision == "ALLOW":
                    self._move(db, task, "QUEUED", decision=decision, ctx=ctx, event="RESUMED")
                    resumed += 1
                elif decision.decision == "BLOCK":
                    self._move(db, task, "BLOCKED", decision=decision, ctx=ctx)
                elif self._reroute(db, task, resource, cache=cache):
                    resumed += 1
                else:
                    outcome = self._hold_limit(db, task, resource)
                    if outcome == "QUEUED":
                        resumed += 1
                    elif outcome != "CANCELLED" and (decision.reason != task.reason or ctx["policy_version"] != task.policy_version):
                        self._move(db, task, "WAITING_POLICY", decision=decision, ctx=ctx)
            self._brief(db)
        if resumed:
            self.wake.set()
        return resumed

    # ------------------------------------------------------ keeping work moving
    def _expired(self, db, task):
        """Expire a task whose time is up. Outside business hours (when set) it is kept until the next opening plus
        the morning grace instead, so nobody wakes to work that died overnight. Returns True when it expired."""
        if not task.expires_at or aware(task.expires_at) >= now():
            return False
        if self.hours.enabled and not self.hours.is_open(now()):
            task.expires_at = self.hours.next_open(now()) + self.hours.grace
            task.updated_at = now()
            db.add(TaskEvent(task_id=task.id, status="HOLD_EXTENDED", decision=task.decision, reason="OUTSIDE_BUSINESS_HOURS",
                             policy_change_id=task.policy_change_id, policy_version=task.policy_version,
                             rule_version=task.rule_version,
                             trace=[{"check": "hours", "label": "Kept until business hours", "result": "INFO",
                                     "expected": "work isn't left to expire while nobody is there",
                                     "observed": f"expires {aware(task.expires_at).isoformat()} instead", "quotes": []}]))
            return False
        self._move(db, task, "EXPIRED", reason="TASK_EXPIRED")
        return True

    def _hold_limit(self, db, task, resource):
        """Apply the workflow's hold limit to a task that is still held. Returns "QUEUED" (a redacted copy will be
        sent), "CANCELLED", "NOTED" (escalated, still waiting) or None (no limit, not reached, or already handled)."""
        config = self.registry.workflow(task.workflow_id)
        if config is None or not config.max_hold_minutes or task.status != "WAITING_POLICY":
            return None
        since = held_since(db, task)
        if since is None or now() - aware(since) < timedelta(minutes=config.max_hold_minutes):
            return None
        action = config.when_held_too_long
        if action == "cancel":
            self._move(db, task, "CANCELLED", reason="HOLD_LIMIT_REACHED")
            return "CANCELLED"
        tried = has_event(db, task, "FALLBACK_REFUSED") or has_event(db, task, "FALLBACK")
        if action == "redact" and self.registry.workspace.redacted_fallback and not tried:
            decision, ctx = evaluate(db, self.registry, provider_id=task.provider_id, resource=as_public(resource))
            if decision.decision == "ALLOW":
                return self._send_redacted(db, task, config, since, decision, ctx)
            self._move(db, task, "WAITING_POLICY", reason=task.reason, event="FALLBACK_REFUSED", trace=decision.trace_dicts())
        # Escalate (also when a redacted copy was refused): once per wait, and the task keeps waiting.
        if has_event(db, task, "OVERDUE"):
            return None
        db.add(TaskEvent(task_id=task.id, status="OVERDUE", decision=task.decision, reason="HOLD_LIMIT_REACHED",
                         policy_change_id=task.policy_change_id, policy_version=task.policy_version,
                         rule_version=task.rule_version))
        return "NOTED"

    def _send_redacted(self, db, task, config, since, decision, ctx):
        step = {"check": "fallback", "label": "Redacted copy after the hold limit", "result": "INFO",
                "expected": f"held work waits at most {config.max_hold_minutes} min, then a redacted copy is sent",
                "observed": f"held since {aware(since).isoformat()} ({task.reason}); the copy is checked again before sending",
                "quotes": []}
        task.fallback, task.status, task.updated_at = "REDACTED", "QUEUED", now()
        task.reason = "REDACTED_FALLBACK"
        db.add(TaskEvent(task_id=task.id, status="FALLBACK", decision=decision.decision, reason="REDACTED_FALLBACK",
                         policy_change_id=task.policy_change_id, policy_version=ctx["policy_version"],
                         rule_version=ctx["rule_version"], trace=[step] + decision.trace_dicts()))
        return "QUEUED"

    def _brief(self, db):
        """At a business-hours opening, hand the briefing callback what is waiting (once a day)."""
        if self.briefing is None:
            return
        opening = due_briefing(self.hours, self.briefed_on)
        if opening is None:
            return
        self.briefed_on = opening.date()
        try:
            self.briefing(briefing(db, self.registry, since=opening - timedelta(hours=24)))
        except Exception as error:  # noqa: BLE001 - a briefing must never affect the queue
            LOG.warning("Morning briefing failed (%s)", type(error).__name__)

    def recover(self):
        """After a restart: settle tasks that were mid-delivery. Never resend them."""
        with self.db_factory.begin() as db:
            for task in db.scalars(select(Task).where(Task.status == "RUNNING")):
                if db.get(Receipt, task.id):
                    self._delivered(db, task)
                else:
                    self._move(db, task, "INTERRUPTED", reason="DELIVERY_OUTCOME_UNKNOWN")

    async def worker(self):
        while True:
            try:
                busy = await self.process_next()
            except Exception as error:  # noqa: BLE001 - keep the worker alive and visible in logs
                LOG.warning("Task worker pass failed (%s)", type(error).__name__)
                busy = False
            if not busy:
                self.wake.clear()
                try:
                    await asyncio.wait_for(self.wake.wait(), timeout=1)
                except TimeoutError:
                    pass

    async def reconciler(self, seconds=2):
        while True:
            await asyncio.sleep(seconds)
            try:
                async with self.lock:
                    self.reconcile_waiting()
            except Exception as error:  # noqa: BLE001
                LOG.warning("Task reconcile pass failed (%s)", type(error).__name__)


def hold_view(db, task, registry):
    """For held work: when this wait began and the workflow's hold limit, so the dashboard can count down."""
    if task.status != "WAITING_POLICY":
        return None
    since = held_since(db, task)
    config = registry.workflow(task.workflow_id) if registry is not None else None
    minutes = config.max_hold_minutes if config is not None else None
    since = aware(since) if since else None
    return {"since": since, "limit_minutes": minutes,
            "action": config.when_held_too_long if config is not None and minutes else None,
            "deadline": since + timedelta(minutes=minutes) if since and minutes else None,
            "overdue": bool(since and minutes and now() >= since + timedelta(minutes=minutes))}


def as_public(resource):
    """The same source, decided as public data: how the engine judges a redacted copy."""
    return SimpleNamespace(service_id=resource.service_id, classification="PUBLIC")


def redaction_step(summary, *, sent):
    replaced = summary["replaced"]
    return {"check": "redaction", "label": "Redacted copy" if sent else "Redacted copy not sent", "result": "INFO" if sent else "FAIL",
            "expected": "every detected value replaced, and nothing the detector is unsure of",
            "observed": (f"{replaced} value{'s' if replaced != 1 else ''} replaced; categories: "
                         + (", ".join(f"{name} {count}" for name, count in summary["by_category"].items()) or "none found")
                         + ("" if sent else f". Not sent: the check said {summary['decision']}, so a person decides.")),
            "quotes": []}


HANDLED_BY = {
    "FICTIONAL": "fictional service (local)",
    "LOCAL": "Privora local stand-in",
    "LOCAL_FALLBACK": "Privora local stand-in (Anthropic unavailable)",
    "ANTHROPIC_API": "Anthropic API",
}


def delivery_view(registry, task, provider, receipt):
    """Who actually processed a delivered document, from the registry and the persisted receipt.

    Only a receipt that records a real provider response counts as having left this machine."""
    if task.status != "DELIVERED":
        return None
    config = registry.provider(task.provider_id) if registry else None
    recorded = (receipt.result or {}).get("handled_by") if receipt else None
    if recorded == "ANTHROPIC_API":
        handled = "ANTHROPIC_API"
    elif registry and registry.workspace.environment == "sandbox":
        handled = "FICTIONAL"
    elif config is not None and config.receiver == "anthropic":
        handled = "LOCAL_FALLBACK"
    else:
        handled = "LOCAL"
    return {"provider": provider.name if provider else task.provider_id, "handled_by": HANDLED_BY[handled],
            "left_this_machine": handled == "ANTHROPIC_API"}


def task_view(db, task, registry, *, with_receipt=True):
    actor = db.get(Actor, task.actor_id)
    workflow = db.get(Workflow, task.workflow_id)
    resource = db.get(LiveResource, task.resource_id)
    provider = db.get(Service, task.provider_id)
    stored = db.get(Receipt, task.id) if with_receipt or task.status == "DELIVERED" else None
    receipt = stored if with_receipt else None
    return {
        "id": task.id, "client_task_id": task.client_task_id, "status": task.status, "decision": task.decision,
        "reason": task.reason, "actor": {"id": task.actor_id, "name": actor.display_name if actor else task.actor_id,
                                          "department": actor.department if actor else ""},
        "workflow": {"id": task.workflow_id, "name": workflow.name if workflow else "", "operation": workflow.operation if workflow else ""},
        "resource": {"id": task.resource_id, "title": resource.title if resource else task.resource_id,
                     "classification": task.classification},
        "provider": {"id": task.provider_id, "name": provider.name if provider else task.provider_id},
        "policy_version": task.policy_version, "rule_version": task.rule_version, "policy_change_id": task.policy_change_id,
        "attempts": task.attempts, "created_at": task.created_at, "updated_at": task.updated_at,
        "expires_at": task.expires_at, "delivered_at": task.delivered_at, "fallback": task.fallback,
        "hold": hold_view(db, task, registry),
        "delivery": delivery_view(registry, task, provider, stored),
        # Set when the task was moved to a pre-approved alternative: the provider its workflow normally uses.
        "rerouted_from": ({"id": workflow.provider_id, "name": getattr(db.get(Service, workflow.provider_id), "name", workflow.provider_id)}
                          if workflow is not None and workflow.provider_id != task.provider_id else None),
        "receipt": {"received_at": receipt.received_at, "byte_count": receipt.byte_count, "processor": receipt.processor,
                    "receiver": receipt.receiver, "result": receipt.result} if receipt else None,
    }


def active_session(db):
    return db.scalar(select(WorkloadSession).where(WorkloadSession.stopped_at.is_(None))
                     .order_by(WorkloadSession.started_at.desc()).limit(1))


def status_counts(db, since=None):
    query = select(Task.status, func.count()).group_by(Task.status)
    if since is not None:
        query = query.where(Task.created_at >= since)
    return {status: count for status, count in db.execute(query)}
