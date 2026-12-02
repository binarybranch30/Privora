"""Privora workspace instance: dashboard API, policy monitor, task worker and MCP gateway.

One process serves one workspace (for example Production or Sandbox) with its own
database and credentials. Every instance runs this same code; only the registry file
and settings differ.
"""
import asyncio
import csv
import io
import json
import logging
import re
import secrets
import time
import unicodedata
from collections import deque
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Literal
from uuid import uuid4

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from mcp.server.fastmcp import Context, FastMCP
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field, SecretStr, StringConstraints, field_validator
from sqlalchemy import func, select
from starlette.responses import JSONResponse

from . import sanitize as autopilot
from .alerts import HoldAlerts
from .claims import DIMENSIONS, EXTENDED_DIMENSIONS, LABELS, describe, enforced
from .db import Change, Receipt, Rule, Service, Version, now, sessions
from .engine import requirement_steps
from .automation import Integrations
from .integrations import register as register_integrations
from .live_config import LiveSettings
from .live_connector import github_text
from .discovery import DiscoveryError, discover as discover_terms, start_url
from .live_fetch import FetchError, SiteScope, fetch_live_policy, fixture_url, permitted_url, registrable_domain
from .live_models import LiveIdentity, LiveResource, LiveReview, LiveSource
from .mcp_common import locked_service
from .observability import RequestMetrics, RequestMetricsMiddleware
from .models import Actor, PolicyClaim, RuleVersion, Task, TaskEvent, Workflow, WorkloadSession
from .policy_state import (apply_rule_change, approve_current, current_requirements, record_observation, revoke_current,
                           version_row, version_states)
from .reading_assist import ReadingSuggestions
from .registry import ConfidentialRequirements, load_registry, sync_registry, token_hash
from .tasks import TaskError, TaskQueue, active_session, aware, delivery_view, evaluate, status_counts, task_view

LOG = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.WARNING)
COOKIE = "privora_session"
MUTATION_HEADER = "x-privora-live"


class Login(BaseModel):
    secret: SecretStr


# What an agent should do next when a tool refuses. The engine's messages stay short; MCP callers get the hint.
NEXT_STEP = {
    "Workflow not available to this actor": "call list_my_workflows for the workflows you may use",
    "Resource is not registered for this workflow": "list_my_workflows shows the resources each workflow accepts",
    "This client task ID was already used for a different request":
        "use a new client_task_id for a new request; reuse one only to retry the same request",
    "Unknown or disabled actor": "this credential's actor is not enabled in this workspace",
}


def agent_error(error):
    message = str(error)
    hint = NEXT_STEP.get(message)
    return ValueError(f"{message}: {hint}" if hint else message)


class ReviewInput(BaseModel):
    version: Annotated[int, Field(ge=1)]
    evidence: Annotated[str, Field(max_length=2000)]

    @field_validator("evidence")
    @classmethod
    def real_evidence(cls, value):
        # Whitespace is not evidence: strip first, then require real text.
        value = value.strip()
        if len(value) < 10:
            raise ValueError("Evidence must be at least 10 characters")
        return value


def same_rule(left, right):
    """Two requirement maps that differ only in the order of their lists are the same rule."""
    def canonical(requirements):
        return {section: {key: sorted(value) if isinstance(value, list) else value for key, value in values.items()}
                for section, values in requirements.items()}
    return canonical(left) == canonical(right)


class RuleInput(BaseModel):
    """A new rule version from the dashboard. The values are checked exactly like the registry file's."""
    training: list[str] = Field(min_length=1)
    retention_max_days: Annotated[int, Field(ge=0, le=3650)]
    sharing: list[str] = Field(min_length=1)
    human_review: list[str] = Field(min_length=1)
    # Extended topics (proposed, awaiting approval): only accepted when workspace.extended_dimensions is on.
    residency: list[str] | None = None
    secondary_use: list[str] | None = None
    deletion: list[str] | None = None
    opt_out: list[str] | None = None
    public_allowed: bool = True
    summary: Annotated[str, Field(max_length=500)] = ""
    reason: Annotated[str, Field(min_length=10, max_length=2000)]


class SanitizeOverride(BaseModel):
    category: Literal["credential", "financial", "personal", "confidential", "infrastructure"]
    action: Literal["allow", "redact", "tokenise", "mask", "review", "block"]
    destination: Annotated[str, Field(max_length=40)] | None = None
    agent: Annotated[str, Field(max_length=80)] | None = None


class SanitizeInput(BaseModel):
    """A payload to preview. The text is used for this request only and never stored or logged."""
    text: Annotated[str, Field(min_length=1, max_length=200000)]
    # A pasted payload or a text file read in the browser. Only the kind and the extension are recorded,
    # never the file name: names like "john_smith_salary.csv" are sensitive themselves.
    source: Literal["text", "file"] = "text"
    file_type: Annotated[str, Field(pattern=r"^[a-z0-9]{1,10}$")] | None = None
    agent: Annotated[str, Field(max_length=80)] | None = None
    destination: Annotated[str, Field(max_length=40)] | None = None
    rules: dict[Literal["credential", "financial", "personal", "confidential", "infrastructure"],
                Literal["allow", "redact", "tokenise", "mask", "review", "block"]] = {}
    overrides: Annotated[list[SanitizeOverride], Field(max_length=40)] = []
    keywords: Annotated[list[Annotated[str, Field(max_length=60)]], Field(max_length=40)] = []
    reviewed: Annotated[dict[Annotated[str, Field(pattern=r"^\d{1,5}:\d{1,5}$")], Literal["confirm", "dismiss"]], Field(max_length=200)] = {}
    record: bool = True


class RevokeInput(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=2000)]


class ProviderInput(BaseModel):
    # A homepage or domain ("openai.com"), or the address of the terms page itself.
    address: Annotated[str, Field(min_length=3, max_length=500)]
    name: Annotated[str, Field(max_length=60)] = ""
    # True when the person picked or pasted the exact page: track it without discovery.
    exact: bool = False


@dataclass(frozen=True)
class AddedProvider:
    """A provider an administrator added from the dashboard. Monitored like a registry provider,
    but no workflow sends work to it until one is configured."""
    id: str
    name: str
    policy_url: str
    category: str = ""
    description: str = "Added from the dashboard."
    processors: list = field(default_factory=list)
    fixture: bool = False
    added: bool = True


MAX_ADDED_PROVIDERS = 60
AUDIT_EXPORT_LIMIT = 10_000
AUDIT_COLUMNS = ["task_id", "created_at", "updated_at", "actor_id", "actor_name", "workflow_id", "workflow_name",
                 "document_id", "document_title", "classification", "provider_id", "provider_name", "policy_version",
                 "rule_version", "status", "decision", "reason", "delivered_at", "handled_by"]


TRACKING_PARAMETER = re.compile(r"utm_.*|ref|source|fbclid|gclid|mc_cid|mc_eid", re.I)


def canonical_address(url):
    """The address to watch: tracking parameters and a trailing slash (except the root) removed."""
    parsed = httpx.URL(url)
    kept = [(key, value) for key, value in parsed.params.multi_items() if not TRACKING_PARAMETER.fullmatch(key)]
    return str(httpx.URL(parsed.copy_with(path=parsed.path.rstrip("/") or "/", query=None), params=kept or None))


def address_key(url):
    """Two addresses with the same key are the same page: www. and the spellings above don't count."""
    parsed = httpx.URL(canonical_address(url))
    host = parsed.host.lower()
    return host.removeprefix("www."), parsed.path, parsed.query


def provider_id_base(name, host):
    """A readable id: the name in ASCII (Bücher -> bucher), or the domain label when nothing ASCII is left."""
    def slug(text):
        plain = "".join(char for char in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(char))
        return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:40]
    return slug(name) or slug(registrable_domain(host).split(".")[0]) or "provider"


def iso(value):
    return aware(value).isoformat() if value is not None else None


def spreadsheet_safe(value):
    """A CSV cell that a spreadsheet shows as text, never runs as a formula."""
    if value is None:
        return ""
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def chunks(items, size=500):
    for start in range(0, len(items), size):
        yield items[start:start + size]


class WorkloadInput(BaseModel):
    rate_per_min: Annotated[int, Field(ge=1, le=240)] = 30


def matches(provided, expected):
    return bool(provided and expected and secrets.compare_digest(provided.encode(), expected.encode()))


def state_json(state):
    return {"dimension": state.dimension, "label": LABELS[state.dimension], "status": state.status, "value": state.value,
            "text": describe(state.dimension, state.value) if state.value is not None else
            ("unclear wording" if state.status == "AMBIGUOUS" else "not stated"),
            "quotes": list(state.quotes), "ambiguous": list(state.ambiguous)}


def mcp_transport_security(public_hosts=()):
    """DNS-rebinding protection for /mcp/: loopback always, plus any host named in LIVE_MCP_PUBLIC_HOSTS (a tunnel that
    lets a cloud client such as a claude.ai or ChatGPT connector reach this instance). Each request still needs an
    actor's bearer token."""
    from mcp.server.transport_security import TransportSecuritySettings
    hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
    origins = ["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"]
    for host in public_hosts:
        hosts += [host, f"{host}:*"]
        origins += [f"https://{host}", f"https://{host}:*"]
    return TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts, allowed_origins=origins)


def create_app(settings, registry, *, fetch=fetch_live_policy, read_github=github_text, schedule=True, discover=discover_terms,
               alert_transport=None, suggestion_client=None):
    db_factory = sessions(settings.database_url)
    lock = asyncio.Lock()
    browser_sessions = {}
    background = []
    registered = registry.monitored()
    queue = TaskQueue(registry, settings, db_factory, lock, read_github=read_github)
    alerts = None
    if settings.alert_webhook and not settings.event_hub:   # with the event hub on, the alert is a work.held subscriber
        alerts = HoldAlerts(settings.alert_webhook, workspace=registry.workspace.id,
                            dashboard_url=settings.dashboard_url, transport=alert_transport)
        queue.alerts = alerts
    cookie_path = f"/api/ws/{registry.workspace.id}"

    def url_check(url, fixture):
        (fixture_url if fixture else lambda value: permitted_url(value, settings.policy_hosts))(url)
        if fixture and not settings.fixture_ca:
            raise ValueError("A fixture policy source needs LIVE_POLICY_FIXTURE_CA")

    # ------------------------------------------------------------ monitoring
    def catalogue(db):
        """Every monitored service: the registry's, plus enabled providers added from the dashboard."""
        items = dict(registered)
        rows = db.execute(select(Service, LiveSource).join(LiveSource, LiveSource.service_id == Service.id)
                          .where(Service.enabled.is_(True), Service.kind == "PROVIDER").order_by(Service.name)).all()
        for service, source in rows:
            if service.id not in items:
                host = httpx.URL(source.configured_url).host
                items[service.id] = AddedProvider(service.id, service.name, source.configured_url, category=host)
        return items

    async def refresh(service_id):
        with db_factory() as db:
            if service_id not in catalogue(db):
                raise HTTPException(404, "Policy source not found")
            source = db.get(LiveSource, service_id)
            url, fixture = source.configured_url, source.fixture
        # A provider added from the dashboard may be read only from its own host.
        # A provider added from the dashboard may be read only from its own company's domain.
        allowed = settings.policy_hosts if service_id in registered else SiteScope(registrable_domain(httpx.URL(url).host))
        attempt, error = now(), None
        try:
            if fixture:
                final_url, content = await fetch(url, allowed, fixture_ca=settings.fixture_ca)
            else:
                final_url, content = await fetch(url, allowed)
        except FetchError as problem:
            error = str(problem)
        except (httpx.HTTPError, OSError, ValueError, TimeoutError):
            error = "FETCH_FAILED"
        async with lock:
            with db_factory.begin() as db:
                service = locked_service(db, service_id)
                source = db.get(LiveSource, service_id)
                before = {"fetch_status": source.fetch_status, "status": service.status}
                source.last_attempt = attempt
                if error:
                    source.fetch_status = error
                    result = {"status": error, "changed": False}
                else:
                    service.source = final_url
                    rule = db.get(Rule, registry.rule.id)
                    version, change = record_observation(db, service, content, rule=rule,
                                                         auto_authorize=registry.workspace.auto_authorize)
                    source.fetch_status = "OK"
                    result = {"status": "OK", "version": version.number, "changed": change is not None,
                              "change_id": change.id if change else None}
            queue.reconcile_waiting()
        integrations.after_refresh(service_id, result, before)
        return result

    async def monitor_loop():
        while True:
            with db_factory() as db:
                watched = list(catalogue(db))
            for service_id in watched:
                try:
                    await refresh(service_id)
                except Exception as error:  # noqa: BLE001 - one failing source must not stop the others
                    LOG.warning("Policy refresh for %s failed (%s)", service_id, type(error).__name__)
            await asyncio.sleep(registry.workspace.check_seconds)

    # ------------------------------------------------------- integrations
    def has_session(request):
        key = request.cookies.get(COOKIE)
        return bool(key and browser_sessions.get(key, 0) > time.monotonic())

    integrations = Integrations(settings, registry, db_factory, queue=queue, catalogue=catalogue, refresh=refresh,
                                fetch=fetch, has_session=has_session, mutation_header=MUTATION_HEADER,
                                transport=alert_transport)
    if integrations.alerts is not None:
        alerts = queue.alerts = integrations.alerts

    # ----------------------------------------------------------------- MCP
    mcp = FastMCP("Privora", stateless_http=True, json_response=True, streamable_http_path="/",
                  transport_security=mcp_transport_security(settings.mcp_public_hosts))

    agent_calls = deque(maxlen=2000)     # (time, actor_id, tool): in memory only, for "connected agents" on the overview

    def caller(ctx: Context, tool=None):
        request = ctx.request_context.request
        actor_id = getattr(request.state, "actor_id", None) if request is not None else None
        if not actor_id:
            raise ValueError("This tool needs an actor credential")
        if tool:
            agent_calls.append((time.time(), actor_id, tool))
        return actor_id

    # Hints for MCP clients. Reading tools change nothing. submit_task can send a document to a provider
    # outside this machine (open world) and is safe to retry with the same client_task_id (idempotent).
    reading = ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=False)

    @mcp.tool(title="List my workflows", annotations=reading)
    def list_my_workflows(ctx: Context) -> dict[str, Any]:
        """List the workflows and registered resources this actor may submit."""
        actor_id = caller(ctx, "list_my_workflows")
        with db_factory() as db:
            items = []
            for workflow in db.scalars(select(Workflow).where(Workflow.actor_id == actor_id, Workflow.enabled)):
                resources = [db.get(LiveResource, rid) for rid in workflow.resource_ids]
                items.append({"id": workflow.id, "name": workflow.name, "operation": workflow.operation,
                              "provider": workflow.provider_id,
                              "resources": [{"id": r.id, "title": r.title, "classification": r.classification} for r in resources if r]})
        return {"actor": actor_id, "workflows": items}

    @mcp.tool(title="Check a transfer (dry run)", annotations=reading)
    def check_transfer(workflow_id: str, resource_id: str, ctx: Context) -> dict[str, Any]:
        """Ask what Privora would decide right now for sending a resource through a workflow, and why.

        Read-only: nothing is sent and no task is created. `outcome` is WOULD_SEND, WOULD_WAIT
        (held until the provider's terms meet the rule or a reviewer approves them) or WOULD_BLOCK.
        `trace` lists every check with what the rule requires, what the terms say and the quoted
        sentences. The answer is advisory: submit_task decides when the task is processed.
        """
        actor_id = caller(ctx, "check_transfer")
        try:
            return jsonable_encoder(queue.check(actor_id, workflow_id, resource_id))
        except TaskError as error:
            raise agent_error(error) from None

    @mcp.tool(title="Submit a document", annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=True))
    def submit_task(workflow_id: str, resource_id: str, client_task_id: str, ctx: Context) -> dict[str, Any]:
        """Submit a registered resource to a workflow. Returns the task and its current status.

        A task may wait (WAITING_POLICY) if the provider's current terms do not meet the
        organisation's rules. Poll get_task_status; waiting is never reported as delivered.
        Retrying with the same client_task_id returns the same task instead of a second one.
        """
        if not 1 <= len(client_task_id) <= 80:
            raise ValueError("client_task_id must be 1-80 characters: use one unique ID per request, "
                             "and reuse it only to retry that request")
        actor_id = caller(ctx, "submit_task")
        with db_factory() as db:
            session = active_session(db)
        try:
            return jsonable_encoder(queue.submit(actor_id, workflow_id, resource_id, client_task_id,
                                                 session_id=session.id if session else None))
        except TaskError as error:
            raise agent_error(error) from None

    @mcp.tool(title="Get a task's status", annotations=reading)
    def get_task_status(task_id: str, ctx: Context) -> dict[str, Any]:
        """Return a task's status, reason and, once delivered, the receiving service's result.

        For a delivered task, `delivery.handled_by` tells who actually processed the document
        (for example Privora's local stand-in rather than the provider), and
        `delivery.left_this_machine` says whether the document was sent off this machine.
        Report these as given; do not assume a provider received the document.
        """
        actor_id = caller(ctx, "get_task_status")
        with db_factory() as db:
            task = db.get(Task, task_id)
            if task is None or task.actor_id != actor_id:
                raise ValueError("Task not found: use an id returned by submit_task or list_my_tasks")
            return jsonable_encoder(task_view(db, task, registry))

    @mcp.tool(title="List my tasks", annotations=reading)
    def list_my_tasks(ctx: Context, limit: int = 20) -> dict[str, Any]:
        """List this actor's most recent tasks. Delivered tasks include `delivery.handled_by`: who actually processed the document."""
        actor_id = caller(ctx, "list_my_tasks")
        with db_factory() as db:
            rows = db.scalars(select(Task).where(Task.actor_id == actor_id).order_by(Task.created_at.desc()).limit(max(1, min(limit, 100))))
            return jsonable_encoder({"tasks": [task_view(db, row, registry, with_receipt=False) for row in rows]})

    @mcp.tool(title="Sandbox workload status", annotations=reading)
    def get_workload_session(ctx: Context) -> dict[str, Any]:
        """Report whether the organisation's simulated workload is switched on (sandbox only)."""
        caller(ctx, "get_workload_session")
        with db_factory() as db:
            session = active_session(db)
            return jsonable_encoder({"active": session is not None, "session_id": session.id if session else None,
                                     "rate_per_min": session.rate_per_min if session else 0})

    mcp_app = mcp.streamable_http_app()

    # ----------------------------------------------------------- lifespan
    @asynccontextmanager
    async def lifespan(_):
        with db_factory.begin() as db:
            sync_registry(db, registry, actor_tokens=settings.actor_tokens, url_check=url_check)
            # A rule raised in the registry file takes effect like a dashboard edit.
            apply_rule_change(db, db.get(Rule, registry.rule.id), auto_authorize=registry.workspace.auto_authorize)
        queue.recover()
        if alerts and integrations.alerts is None:
            with db_factory() as db:
                alerts.prime(db)
        await integrations.start(schedule)
        async with mcp.session_manager.run():
            tasks = []
            if schedule:
                tasks = [asyncio.create_task(monitor_loop()), asyncio.create_task(queue.worker()),
                         asyncio.create_task(queue.reconciler())]
            background[:] = tasks
            try:
                yield
            finally:
                for task in tasks:
                    task.cancel()
                for task in tasks:
                    with suppress(asyncio.CancelledError):
                        await task
                await queue.pool.close()
                await integrations.stop()
                if alerts:
                    with suppress(Exception):
                        await asyncio.wait_for(alerts.drain(), timeout=6)
                db_factory.kw["bind"].dispose()

    # The interactive API docs map every endpoint for anyone who can reach the port, so they are off unless asked for.
    docs = getattr(settings, "api_docs", False)
    app = FastAPI(title=f"Privora · {registry.workspace.name}", lifespan=lifespan,
                  docs_url="/docs" if docs else None, redoc_url="/redoc" if docs else None,
                  openapi_url="/openapi.json" if docs else None)
    app.mount("/mcp", mcp_app)
    app.state.queue, app.state.refresh, app.state.db_factory, app.state.alerts = queue, refresh, db_factory, alerts
    app.state.integrations = integrations

    @app.middleware("http")
    async def authenticate_mcp(request, call_next):
        if request.url.path.rstrip("/") == "/mcp":
            header = request.headers.get("authorization") or ""
            token = header[7:] if header.startswith("Bearer ") else ""
            actor_id = None
            if token and not matches(token, settings.mcp_secret):
                with db_factory() as db:
                    actor = db.scalar(select(Actor).where(Actor.token_hash == token_hash(token), Actor.enabled))
                    actor_id = actor.id if actor else None
                if actor_id is None:
                    return JSONResponse({"detail": "MCP credential required"}, status_code=401, headers={"WWW-Authenticate": "Bearer"})
            elif not token:
                return JSONResponse({"detail": "MCP credential required"}, status_code=401, headers={"WWW-Authenticate": "Bearer"})
            request.state.actor_id = actor_id
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    # Request metrics for the observability page. Added after the MCP check so it is the outer layer
    # and also times requests that check refuses.
    metrics = RequestMetrics()
    app.state.metrics = metrics
    app.add_middleware(RequestMetricsMiddleware, metrics=metrics, routes=app)

    def admin(request: Request):
        if has_session(request) or integrations.token_read(request):   # a read-scoped automation token may GET
            return
        raise HTTPException(401, "Sign in to this workspace")

    def mutation(request: Request, _: Annotated[None, Depends(admin)]):
        if request.headers.get(MUTATION_HEADER) != "1":
            raise HTTPException(403, "Mutation header required")

    @app.post("/api/session")
    async def login(body: Login, request: Request, response: Response):
        if request.headers.get(MUTATION_HEADER) != "1" or not matches(body.secret.get_secret_value(), settings.admin_secret):
            raise HTTPException(401, "Invalid credentials")
        for key in [key for key, expiry in browser_sessions.items() if expiry <= time.monotonic()]:
            browser_sessions.pop(key)
        if len(browser_sessions) >= 32:
            raise HTTPException(429, "Too many sessions")
        token = secrets.token_urlsafe(32)
        browser_sessions[token] = time.monotonic() + 8 * 3600
        response.set_cookie(COOKIE, token, httponly=True, samesite="strict", path=cookie_path, max_age=8 * 3600)
        return {"authenticated": True}

    @app.delete("/api/session", dependencies=[Depends(mutation)])
    async def logout(request: Request, response: Response):
        browser_sessions.pop(request.cookies.get(COOKIE), None)
        response.delete_cookie(COOKIE, path=cookie_path)
        return {"authenticated": False}

    @app.get("/api/health")
    async def health():
        return {"workspace": registry.workspace.id, "workers": [not task.done() for task in background]}

    # --------------------------------------------------------- read models
    def provider_summary(db, service, config):
        source = db.get(LiveSource, service.id)
        current = version_row(db, service.id, service.current_version)
        states = version_states(db, current)
        requirement = current_requirements(db, db.get(Rule, registry.rule.id))
        checks = {step.check: step.result for step in requirement_steps(states, requirement.requirements["CONFIDENTIAL"])} if states else {}
        extended = enforced(requirement.requirements["CONFIDENTIAL"]) if requirement else ()
        counts = dict(db.execute(select(Task.status, func.count()).where(Task.provider_id == service.id).group_by(Task.status)).all())
        return {
            "id": service.id, "name": service.name, "kind": service.kind,
            "category": getattr(config, "category", ""), "description": getattr(config, "description", ""),
            "processors": getattr(config, "processors", []), "added": getattr(config, "added", False),
            "policy_url": source.configured_url if source else None, "fetch_status": source.fetch_status if source else "INTERNAL",
            "last_checked": service.last_checked, "last_attempt": source.last_attempt if source else None,
            "status": service.status, "reason": service.reason, "approval_origin": service.approval_origin,
            "current_version": service.current_version, "approved_version": service.approved_version,
            "dimensions": [state_json(states[name]) | {"check": checks.get(name)} for name in DIMENSIONS] if states else [],
            # Readings of the extended topics. `enforced` is false unless the current rule version sets a requirement.
            "extended_dimensions": [state_json(states[name]) | {"check": checks.get(name), "enforced": name in extended}
                                    for name in EXTENDED_DIMENSIONS] if states else [],
            "tasks": counts,
        }

    @app.get("/api/observability", dependencies=[Depends(admin)])
    async def observability(minutes: int = 5):
        """Live request metrics for this instance: traffic per minute, failures, latency, active clients."""
        return metrics.snapshot(minutes)

    @app.get("/api/workspace", dependencies=[Depends(admin)])
    async def workspace():
        with db_factory() as db:
            rule = current_requirements(db, db.get(Rule, registry.rule.id))
            return jsonable_encoder({**registry.workspace.model_dump(), "rule": {
                "id": registry.rule.id, "version": rule.version if rule else None,
                "summary": (rule.summary if rule else "") or registry.rule.summary,
                "requirements": rule.requirements if rule else {}}})

    @app.get("/api/overview", dependencies=[Depends(admin)])
    async def overview():
        with db_factory() as db:
            day = now() - timedelta(days=1)
            sources = {source.id for source in registry.sources}
            providers = [provider_summary(db, db.get(Service, key), item) for key, item in catalogue(db).items()
                         if key not in sources and db.get(Service, key)]
            # Document sources with watched terms: confidential reads from them need their terms approved too.
            watched_sources = [provider_summary(db, db.get(Service, item.id), item) for item in registry.sources
                               if db.get(Service, item.id) and db.get(LiveSource, item.id)]
            actors = []
            for actor in registry.actors:
                counts = dict(db.execute(select(Task.status, func.count()).where(Task.actor_id == actor.id).group_by(Task.status)).all())
                workflows = [w for w in registry.workflows if w.actor == actor.id]
                actors.append({"id": actor.id, "name": actor.name, "department": actor.department, "title": actor.title,
                               "workflows": [{"id": w.id, "name": w.name, "provider": w.provider} for w in workflows], "tasks": counts})
            session = active_session(db)
            # Removed providers keep their audit history, but don't headline the overview.
            latest = db.scalar(select(Change).join(Service, Service.id == Change.service_id)
                               .where(Change.previous_id.is_not(None), Service.enabled.is_(True)).order_by(Change.id.desc()).limit(1))
            return jsonable_encoder({
                "workspace": registry.workspace.model_dump(),
                "counts": status_counts(db), "counts_24h": status_counts(db, day),
                "providers": providers, "sources": watched_sources, "actors": actors,
                "workload": {"active": session is not None, "session_id": session.id if session else None,
                             "started_at": session.started_at if session else None, "rate_per_min": session.rate_per_min if session else None},
                "latest_change": change_brief(db, latest) if latest else None,
                "waiting": db.scalar(select(func.count()).select_from(Task).where(Task.status == "WAITING_POLICY")),
                # Held work moved to a pre-approved alternative in the last day (workspace.reroute).
                "rerouted_24h": db.scalar(select(func.count(func.distinct(TaskEvent.task_id)))
                                          .where(TaskEvent.status == "REROUTED", TaskEvent.at >= day)) or 0,
            })

    @app.get("/api/fallbacks", dependencies=[Depends(admin)])
    async def fallbacks():
        """Each workflow's route: its own provider, then its pre-approved backups, each decided by the engine now
        (read-only), and where confidential work goes at this moment. Plus what moved in the last day."""
        day = now() - timedelta(days=1)
        with db_factory() as db:
            names = {service.id: service.name for service in db.scalars(select(Service))}
            people = {actor.id: actor.display_name for actor in db.scalars(select(Actor))}
            moved_counts = {}
            # Tasks now with a provider other than their workflow's own were moved there by rerouting.
            for workflow_id, _, target in db.execute(
                    select(Task.workflow_id, Workflow.provider_id, Task.provider_id)
                    .join(Workflow, Workflow.id == Task.workflow_id)
                    .where(Task.updated_at >= day, Task.provider_id != Workflow.provider_id)).all():
                moved_counts.setdefault(workflow_id, {}).setdefault(target, 0)
                moved_counts[workflow_id][target] += 1
            held = dict(db.execute(select(Task.workflow_id, func.count()).where(Task.status == "WAITING_POLICY")
                                   .group_by(Task.workflow_id)).all())
            routes = []
            for config in registry.workflows:
                documents = [db.get(LiveResource, rid) for rid in config.resources]
                sample = next((doc for doc in documents if doc is not None and doc.classification == "CONFIDENTIAL"),
                              next((doc for doc in documents if doc is not None), None))
                if sample is None:
                    continue
                stops = []
                for position, provider_id in enumerate([config.provider, *config.alternatives]):
                    decision, _ = evaluate(db, registry, provider_id=provider_id, resource=sample)
                    stops.append({"id": provider_id, "name": names.get(provider_id, provider_id),
                                  "role": "primary" if position == 0 else "backup", "position": position,
                                  "decision": decision.decision, "reason": decision.reason, "active": False})
                usable = [stop for stop in stops if stop["decision"] == "ALLOW"
                          and (stop["role"] == "primary" or registry.workspace.reroute)]
                if usable:
                    usable[0]["active"] = True
                state = ("PRIMARY" if usable and usable[0]["role"] == "primary" else
                         "BACKUP" if usable else "WAITING")
                routes.append({"id": config.id, "name": config.name,
                               "actor": {"id": config.actor, "name": people.get(config.actor, config.actor)},
                               "classification": sample.classification, "route": stops, "state": state,
                               "active": usable[0]["id"] if usable else None, "held_now": held.get(config.id, 0),
                               "moved_24h": moved_counts.get(config.id, {}),
                               "max_hold_minutes": config.max_hold_minutes, "when_held_too_long": config.when_held_too_long})
        routes.sort(key=lambda item: (len(item["route"]) == 1, item["state"] == "PRIMARY", item["name"]))
        return jsonable_encoder({"reroute": registry.workspace.reroute, "workflows": routes,
                                 "with_backup": sum(len(item["route"]) > 1 for item in routes),
                                 "without_backup": sum(len(item["route"]) == 1 for item in routes)})

    @app.get("/api/agents/recent", dependencies=[Depends(admin)])
    async def recent_agents(seconds: int = 300):
        """People whose agents called Privora's MCP tools recently, and which tools. From memory since the instance
        started: counts and tool names only, never arguments."""
        window = max(30, min(seconds, 3600))
        since = time.time() - window
        seen = {}
        for at, actor_id, tool in list(agent_calls):
            if at < since:
                continue
            entry = seen.setdefault(actor_id, {"calls": 0, "tools": {}, "last_at": at, "last_tool": tool})
            entry["calls"] += 1
            entry["tools"][tool] = entry["tools"].get(tool, 0) + 1
            if at >= entry["last_at"]:
                entry["last_at"], entry["last_tool"] = at, tool
        with db_factory() as db:
            names = {actor.id: actor.display_name for actor in db.scalars(select(Actor).where(Actor.id.in_(list(seen))))}
        agents = [{"actor": {"id": actor_id, "name": names.get(actor_id, actor_id)}, "calls": entry["calls"],
                   "tools": entry["tools"], "last_tool": entry["last_tool"],
                   "last_at": datetime.fromtimestamp(entry["last_at"], timezone.utc).isoformat()}
                  for actor_id, entry in sorted(seen.items(), key=lambda item: -item[1]["last_at"])]
        return {"window_seconds": window, "agents": agents, "calls": sum(item["calls"] for item in agents)}

    def change_brief(db, change):
        service = db.get(Service, change.service_id)
        version = db.get(Version, change.version_id)
        previous = db.get(Version, change.previous_id) if change.previous_id else None
        return {"id": change.id, "service_id": change.service_id, "service": service.name if service else change.service_id,
                "observed_at": change.observed_at, "relevance": change.relevance, "enforcement": change.enforcement,
                "reason": change.reason, "carried_forward": change.carried_forward,
                "version": version.number if version else None, "previous_version": previous.number if previous else None,
                "is_current": bool(version and service and version.number == service.current_version),
                "service_status": service.status if service else None,
                "dimensions": change.clauses or [],
                "held": db.scalar(select(func.count()).select_from(Task).where(Task.policy_change_id == change.id,
                                                                               Task.status == "WAITING_POLICY"))}

    @app.get("/api/tasks", dependencies=[Depends(admin)])
    async def tasks(response: Response, status: str | None = None, provider: str | None = None, actor: str | None = None,
                    classification: str | None = None, change: int | None = None, limit: int = 50, offset: int = 0):
        """Tasks, most recently updated first. The total matching count is in X-Total-Count for paging."""
        with db_factory() as db:
            filters = []
            if status:
                filters.append(Task.status.in_(status.split(",")))
            if provider:
                filters.append(Task.provider_id == provider)
            if actor:
                filters.append(Task.actor_id == actor)
            if classification:
                filters.append(Task.classification == classification)
            if change is not None:
                filters.append(Task.policy_change_id == change)
            total = db.scalar(select(func.count()).select_from(Task).where(*filters))
            response.headers["X-Total-Count"] = str(total)
            query = (select(Task).where(*filters).order_by(Task.updated_at.desc(), Task.id)
                     .offset(max(0, offset)).limit(max(1, min(limit, 200))))
            return jsonable_encoder([task_view(db, row, registry) for row in db.scalars(query)])

    @app.get("/api/tasks/{task_id}", dependencies=[Depends(admin)])
    async def task_detail(task_id: str):
        with db_factory() as db:
            task = db.get(Task, task_id)
            if task is None:
                raise HTTPException(404, "Task not found")
            events = [{"id": e.id, "at": e.at, "status": e.status, "decision": e.decision, "reason": e.reason,
                       "policy_change_id": e.policy_change_id, "policy_version": e.policy_version,
                       "rule_version": e.rule_version, "trace": e.trace}
                      for e in db.scalars(select(TaskEvent).where(TaskEvent.task_id == task_id).order_by(TaskEvent.id))]
            return jsonable_encoder(task_view(db, task, registry) | {"events": events})

    @app.get("/api/events", dependencies=[Depends(admin)])
    async def events(after: int = 0, limit: int = 200):
        with db_factory() as db:
            if after <= 0:
                # First load: start from the recent past rather than replaying all history.
                latest = db.scalar(select(func.max(TaskEvent.id))) or 0
                after = max(0, latest - min(limit, 60))
            rows = db.execute(select(TaskEvent, Task).join(Task, Task.id == TaskEvent.task_id)
                              .where(TaskEvent.id > after).order_by(TaskEvent.id).limit(max(1, min(limit, 500)))).all()
            items = [{"id": e.id, "at": e.at, "status": e.status, "decision": e.decision, "reason": e.reason,
                      "task_id": t.id, "actor_id": t.actor_id, "provider_id": t.provider_id,
                      "classification": t.classification, "resource_id": t.resource_id,
                      "policy_change_id": e.policy_change_id} for e, t in rows]
            return jsonable_encoder({"events": items, "cursor": items[-1]["id"] if items else after})

    @app.get("/api/activity", dependencies=[Depends(admin)])
    async def activity(minutes: int = 30, provider: str | None = None):
        """Decisions per minute for a recent window (delivered, held, blocked), plus the policy changes
        observed in it, so a chart can show work being held from the moment terms changed."""
        minutes = max(5, min(minutes, 180))
        end = now().replace(second=0, microsecond=0) + timedelta(minutes=1)
        start = end - timedelta(minutes=minutes)
        kinds = {"DELIVERED": "delivered", "WAITING_POLICY": "held", "BLOCKED": "blocked"}
        buckets = [{"at": start + timedelta(minutes=i), "delivered": 0, "held": 0, "blocked": 0} for i in range(minutes)]
        with db_factory() as db:
            query = (select(TaskEvent.at, TaskEvent.status).join(Task, Task.id == TaskEvent.task_id)
                     .where(TaskEvent.at >= start, TaskEvent.status.in_(list(kinds))))
            if provider:
                query = query.where(Task.provider_id == provider)
            for at, status in db.execute(query):
                index = int((aware(at) - start).total_seconds() // 60)
                if 0 <= index < minutes:
                    buckets[index][kinds[status]] += 1
            changes = select(Change).join(Service, Service.id == Change.service_id).where(
                Change.observed_at >= start, Change.previous_id.is_not(None), Service.enabled.is_(True))
            if provider:
                changes = changes.where(Change.service_id == provider)
            marks = [change_brief(db, row) for row in db.scalars(changes.order_by(Change.observed_at))]
        return jsonable_encoder({"start": start, "minutes": minutes, "buckets": buckets,
                                 "changes": [{"id": c["id"], "at": c["observed_at"], "service": c["service"], "version": c["version"],
                                              "enforcement": c["enforcement"], "relevance": c["relevance"]} for c in marks]})

    @app.get("/api/monitor", dependencies=[Depends(admin)])
    async def monitor_health():
        """Read-only health of every watched terms page: when it was last read, whether the latest read worked,
        and how long the last good version may keep deciding (the workspace's grace period). Seconds are
        computed on the server so the dashboard doesn't depend on the viewer's clock."""
        check, grace = registry.workspace.check_seconds, registry.workspace.stale_seconds
        # The monitor reads every source once per pass and then sleeps; a pass that hasn't happened for
        # three intervals (plus slack for slow sites) means the monitor itself has stopped.
        late_after = 3 * check + 30
        at = now()
        items = []
        with db_factory() as db:
            for key in catalogue(db):
                service, source = db.get(Service, key), db.get(LiveSource, key)
                if service is None or source is None:
                    continue
                success, attempt = aware(service.last_checked), aware(source.last_attempt)
                since = max(0, int((at - success).total_seconds())) if success else None
                since_attempt = max(0, int((at - attempt).total_seconds())) if attempt else None
                remaining = max(0, grace - since) if since is not None else None
                failing = source.fetch_status not in {"OK", "PENDING"}
                if success is None:
                    state = "UNREADABLE" if failing else "PENDING"
                elif since > grace:
                    state = "EXPIRED"
                elif failing:
                    state = "FAILING"
                elif since_attempt is not None and since_attempt > late_after:
                    state = "LATE"
                else:
                    state = "OK"
                items.append({"id": service.id, "name": service.name, "kind": service.kind,
                              "policy_url": source.configured_url, "fetch_status": source.fetch_status, "state": state,
                              "last_success": success, "last_attempt": attempt,
                              "seconds_since_success": since, "seconds_since_attempt": since_attempt,
                              "grace_remaining_seconds": remaining})
        items.sort(key=lambda item: (item["state"] == "OK", item["name"].lower()))
        return jsonable_encoder({"checked_at": at, "check_seconds": check, "stale_seconds": grace,
                                 "stale": [item["id"] for item in items if item["state"] not in {"OK", "PENDING"}],
                                 "services": items})

    @app.get("/api/services", dependencies=[Depends(admin)])
    async def services():
        with db_factory() as db:
            configs = catalogue(db)
            rows = [db.get(Service, key) for key in configs]
            return jsonable_encoder([provider_summary(db, row, configs[row.id]) for row in rows if row])

    @app.get("/api/services/{service_id}", dependencies=[Depends(admin)])
    async def service_detail(service_id: str):
        with db_factory() as db:
            service = db.get(Service, service_id)
            config = catalogue(db).get(service_id)
            if service is None or config is None:
                raise HTTPException(404, "Service not found")
            versions = []
            for version in db.scalars(select(Version).where(Version.service_id == service_id).order_by(Version.number.desc()).limit(50)):
                versions.append({"number": version.number, "observed_at": version.observed_at, "digest": version.digest,
                                 "claims_digest": version.claims_digest, "authorized_by": version.authorized_by,
                                 "source": version.source})
            current = version_row(db, service_id, service.current_version)
            stored = [{"dimension": c.dimension, "value": c.value, "status": c.status, "quote": c.quote,
                       "text": describe(c.dimension, c.value) if c.value else "unclear wording"}
                      for c in db.scalars(select(PolicyClaim).where(PolicyClaim.version_id == current.id))] if current else []
            claims = [item for item in stored if item["dimension"] in DIMENSIONS]
            extended_claims = [item for item in stored if item["dimension"] in EXTENDED_DIMENSIONS]
            changes = [change_brief(db, c) for c in db.scalars(select(Change).where(Change.service_id == service_id).order_by(Change.id.desc()).limit(50))]
            reviews = [{"version": r.version, "action": "REVOKED" if r.applicability == "REVOKED" else "APPROVED",
                        "text": r.agreement, "at": r.reviewed_at}
                       for r in db.scalars(select(LiveReview).where(LiveReview.service_id == service_id)
                                           .order_by(LiveReview.id.desc()).limit(50))]
            return jsonable_encoder(provider_summary(db, service, config) | {
                "versions": versions, "content": current.content if current else None, "claims": claims,
                "extended_claims": extended_claims, "changes": changes,
                "reviews": reviews,
                "workflows": [w.model_dump() for w in registry.workflows if w.provider == service_id],
            })

    @app.get("/api/changes", dependencies=[Depends(admin)])
    async def changes(limit: int = 50):
        with db_factory() as db:
            # Removed providers' changes stay in the database for audit but leave the working list.
            rows = db.scalars(select(Change).join(Service, Service.id == Change.service_id).where(Service.enabled.is_(True))
                              .order_by(Change.id.desc()).limit(max(1, min(limit, 200))))
            return jsonable_encoder([change_brief(db, row) for row in rows])

    @app.get("/api/changes/{change_id}", dependencies=[Depends(admin)])
    async def change_detail(change_id: int):
        with db_factory() as db:
            change = db.get(Change, change_id)
            if change is None:
                raise HTTPException(404, "Policy change not found")
            version = db.get(Version, change.version_id)
            previous = db.get(Version, change.previous_id) if change.previous_id else None
            observed = aware(change.observed_at)
            affected = []
            for workflow in [w for w in registry.workflows if w.provider == change.service_id]:
                resources = [db.get(LiveResource, rid) for rid in workflow.resources]
                outcomes = {}
                for resource in resources:
                    if resource and resource.classification not in outcomes:
                        decision, _ = evaluate(db, registry, provider_id=workflow.provider, resource=resource)
                        outcomes[resource.classification] = {"decision": decision.decision, "reason": decision.reason}
                counts = dict(db.execute(select(Task.status, func.count()).where(Task.workflow_id == workflow.id,
                              Task.policy_change_id == change_id).group_by(Task.status)).all())
                actor = next((a for a in registry.actors if a.id == workflow.actor), None)
                affected.append({"workflow": workflow.id, "name": workflow.name, "actor": workflow.actor,
                                 "actor_name": actor.name if actor else workflow.actor,
                                 "department": actor.department if actor else "",
                                 "outcomes": outcomes, "held": counts.get("WAITING_POLICY", 0)})
            after = db.execute(select(Task.status, func.count()).where(Task.provider_id == change.service_id,
                               Task.updated_at >= observed).group_by(Task.status)).all()
            elsewhere = db.scalar(select(func.count()).select_from(Task).where(Task.provider_id != change.service_id,
                                  Task.status == "DELIVERED", Task.delivered_at >= observed))
            candidates = [task_view(db, t, registry, with_receipt=False) for t in db.scalars(
                select(Task).where(Task.provider_id == change.service_id, Task.status == "DELIVERED",
                                   Task.classification == "CONFIDENTIAL", Task.policy_version == (previous.number if previous else -1))
                .order_by(Task.delivered_at.desc()).limit(25))] if previous else []
            held = [task_view(db, t, registry, with_receipt=False) for t in db.scalars(
                select(Task).where(Task.policy_change_id == change_id, Task.status == "WAITING_POLICY").order_by(Task.created_at).limit(50))]
            sample = db.scalar(select(TaskEvent).where(TaskEvent.policy_change_id == change_id, TaskEvent.trace.is_not(None))
                               .order_by(TaskEvent.id.desc()).limit(1))
            # Agents resubmit the same documents, so held work reads best grouped by document.
            groups = []
            for workflow_id, resource_id, actor_id, classification, count, first, last in db.execute(
                    select(Task.workflow_id, Task.resource_id, Task.actor_id, Task.classification, func.count(),
                           func.min(Task.created_at), func.max(Task.created_at))
                    .where(Task.policy_change_id == change_id, Task.status == "WAITING_POLICY")
                    .group_by(Task.workflow_id, Task.resource_id, Task.actor_id, Task.classification)
                    .order_by(func.count().desc(), Task.resource_id)).all():
                resource, actor = db.get(LiveResource, resource_id), db.get(Actor, actor_id)
                workflow = db.get(Workflow, workflow_id)
                groups.append({"workflow": {"id": workflow_id, "name": workflow.name if workflow else workflow_id},
                               "resource": {"id": resource_id, "title": resource.title if resource else resource_id,
                                            "classification": classification},
                               "actor": {"id": actor_id, "name": actor.display_name if actor else actor_id},
                               "count": count, "first_held": first, "last_held": last})
            # Work this change held that moved to a pre-approved alternative (workspace.reroute), newest first.
            rerouted = []
            for event in db.scalars(select(TaskEvent).where(TaskEvent.policy_change_id == change_id, TaskEvent.status == "REROUTED")
                                    .order_by(TaskEvent.id.desc()).limit(50)):
                step = (event.trace or [{}])[0]
                moved = db.get(Task, event.task_id)
                rerouted.append({"task": task_view(db, moved, registry, with_receipt=False) if moved else None, "at": event.at,
                                 "from": step.get("from"), "to": step.get("to"), "held_reason": step.get("held_reason")})
            return jsonable_encoder(change_brief(db, change) | {
                "rerouted": rerouted,
                "passages": change.passages, "rule": change.rule,
                "content": version.content if version else "", "previous_content": previous.content if previous else "",
                "workflows": affected, "after_observation": dict(after), "delivered_elsewhere": elsewhere,
                "review_candidates": candidates, "held_tasks": held, "held_groups": groups,
                "trace": sample.trace if sample else None,
            })

    @app.get("/api/services/{service_id}/blast-radius", dependencies=[Depends(admin)])
    async def blast_radius(service_id: str, version: int | None = None):
        """What this service has already received, per version of its terms, and what could reach it next.

        Every delivery records the terms version it was decided under, so the documents, agents and bytes
        that left under one version are exact. Deliveries can't be recalled; this says what and who."""
        with db_factory() as db:
            service = db.get(Service, service_id)
            if service is None or service_id not in catalogue(db):
                raise HTTPException(404, "Service not found")
            people = {actor.id: actor for actor in registry.actors}
            observed = {row.number: aware(row.observed_at) for row in db.scalars(
                select(Version).where(Version.service_id == service_id).order_by(Version.number))}
            titles = {}

            def title(resource_id):
                if resource_id not in titles:
                    resource = db.get(LiveResource, resource_id)
                    titles[resource_id] = resource.title if resource else resource_id
                return titles[resource_id]

            query = (select(Task.policy_version, Task.resource_id, Task.classification, Task.actor_id, func.count(),
                            func.min(Task.delivered_at), func.max(Task.delivered_at), func.coalesce(func.sum(Receipt.byte_count), 0))
                     .outerjoin(Receipt, Receipt.request_id == Task.id)
                     .where(Task.provider_id == service_id, Task.status == "DELIVERED"))
            if version is not None:
                query = query.where(Task.policy_version == version)
            versions = {}
            for number, resource_id, classification, actor_id, count, first, last, size in db.execute(
                    query.group_by(Task.policy_version, Task.resource_id, Task.classification, Task.actor_id)):
                entry = versions.setdefault(number, {"version": number, "deliveries": 0, "confidential_deliveries": 0,
                                                     "bytes": 0, "documents": {}, "agents": {}})
                entry["deliveries"] += count
                entry["bytes"] += int(size or 0)
                if classification == "CONFIDENTIAL":
                    entry["confidential_deliveries"] += count
                document = entry["documents"].setdefault(resource_id, {
                    "id": resource_id, "title": title(resource_id), "classification": classification,
                    "deliveries": 0, "bytes": 0, "first": first, "last": last, "agents": []})
                document["deliveries"] += count
                document["bytes"] += int(size or 0)
                document["first"], document["last"] = min(document["first"], first), max(document["last"], last)
                person = people.get(actor_id)
                name = person.name if person else actor_id
                if name not in document["agents"]:
                    document["agents"].append(name)
                agent = entry["agents"].setdefault(actor_id, {"id": actor_id, "name": name,
                                                              "department": person.department if person else "",
                                                              "deliveries": 0, "confidential_deliveries": 0})
                agent["deliveries"] += count
                if classification == "CONFIDENTIAL":
                    agent["confidential_deliveries"] += count
            numbers = sorted(observed)
            result = []
            for number in sorted(versions, key=lambda item: -1 if item is None else item, reverse=True):
                entry = versions[number]
                later = [n for n in numbers if number is not None and n > number]
                documents = sorted(entry["documents"].values(), key=lambda item: (item["classification"] != "CONFIDENTIAL", -item["deliveries"]))
                agents = sorted(entry["agents"].values(), key=lambda item: -item["deliveries"])
                result.append(entry | {
                    "from": observed.get(number), "until": observed[later[0]] if later else None,
                    "confidential_documents": sum(item["classification"] == "CONFIDENTIAL" for item in documents),
                    "departments": sorted({item["department"] for item in agents if item["department"]}),
                    "documents": documents, "agents": agents})
            held = {}
            for resource_id, actor_id, count in db.execute(
                    select(Task.resource_id, Task.actor_id, func.count())
                    .where(Task.provider_id == service_id, Task.status == "WAITING_POLICY")
                    .group_by(Task.resource_id, Task.actor_id)):
                item = held.setdefault(resource_id, {"id": resource_id, "title": title(resource_id), "held": 0, "agents": []})
                item["held"] += count
                person = people.get(actor_id)
                item["agents"].append(person.name if person else actor_id)
            # Work moved by rerouting (workspace.reroute): away from this service's workflows, or into this service.
            primary = select(Workflow.id).where(Workflow.provider_id == service_id)
            rerouted = {
                "away": dict(db.execute(select(Task.status, func.count()).where(Task.workflow_id.in_(primary),
                                        Task.provider_id != service_id).group_by(Task.status)).all()),
                "in": dict(db.execute(select(Task.status, func.count()).join(Workflow, Workflow.id == Task.workflow_id)
                                      .where(Task.provider_id == service_id, Workflow.provider_id != service_id)
                                      .group_by(Task.status)).all()),
                "alternatives": [{"workflow": w.id, "alternatives": w.alternatives} for w in registry.workflows
                                 if w.provider == service_id and w.alternatives],
            }
            workflows = [w for w in registry.workflows if w.provider == service_id]
            registered = {}
            for workflow in workflows:
                for resource_id in workflow.resources:
                    resource = db.get(LiveResource, resource_id)
                    if resource:
                        registered[resource_id] = {"id": resource_id, "title": resource.title, "classification": resource.classification}
            return jsonable_encoder({
                "service": {"id": service.id, "name": service.name},
                "current_version": service.current_version, "approved_version": service.approved_version,
                "versions": result, "rerouted": rerouted,
                "held": {"tasks": sum(item["held"] for item in held.values()),
                         "documents": sorted(held.values(), key=lambda item: -item["held"])},
                "registered": {"workflows": len(workflows),
                               "agents": sorted({(people[w.actor].name if w.actor in people else w.actor) for w in workflows}),
                               "documents": sorted(registered.values(), key=lambda item: (item["classification"] != "CONFIDENTIAL", item["title"]))},
            })

    # ------------------------------------------------------ Privacy Autopilot (preview)
    # Phase 1: the same engine the delivery path will use, run on text a person pastes. Nothing here
    # changes a decision about real traffic. History keeps metadata only: never the text or the values.
    autopilot_sessions: deque = deque(maxlen=200)

    @app.get("/api/sanitize/config", dependencies=[Depends(admin)])
    async def sanitize_config():
        return {"categories": list(autopilot.CATEGORIES), "actions": list(autopilot.ACTIONS),
                "defaults": autopilot.DEFAULT_RULES,
                "destinations": [{"id": key, "name": value["name"], "overrides": value["overrides"]} for key, value in autopilot.DESTINATIONS.items()],
                "agents": [{"id": actor.id, "name": actor.name, "department": actor.department} for actor in registry.actors],
                "enforcement": "preview"}

    @app.post("/api/sanitize/preview", dependencies=[Depends(mutation)])
    async def sanitize_preview(body: SanitizeInput):
        if body.destination and body.destination not in autopilot.DESTINATIONS:
            raise HTTPException(422, "Unknown destination")
        result = autopilot.assess(body.text, rules=body.rules, destination=body.destination, agent=body.agent,
                                  overrides=[item.model_dump() for item in body.overrides], keywords=body.keywords,
                                  reviewed=body.reviewed)
        session = {"id": "AP-" + uuid4().hex[:10].upper(), "at": now(), "agent": body.agent, "destination": body.destination,
                   "characters": len(body.text), "source": body.source, "file_type": body.file_type if body.source == "file" else None,
                   "findings": result.summary["findings"],
                   "transformations": result.summary["transformations"], "high_risk": result.summary["high_risk"],
                   "by_category": result.summary["by_category"], "by_severity": result.summary["by_severity"],
                   "actions": sorted({item["action"] for item in result.findings}), "decision": result.decision,
                   "rules": result.rules, "enforcement": "preview"}
        if body.record:
            autopilot_sessions.appendleft(session)
        integrations.after_autopilot(session)
        return jsonable_encoder({"session": session, "findings": result.findings, "sanitised": result.sanitised,
                                 "transformations": result.transformations, "decision": result.decision,
                                 "reasons": result.reasons, "rules": result.rules, "summary": result.summary})

    @app.get("/api/sanitize/sessions", dependencies=[Depends(admin)])
    async def sanitize_sessions(limit: int = 50):
        return jsonable_encoder(list(autopilot_sessions)[:max(1, min(limit, 200))])

    # ------------------------------------- reading suggestions (proposed, awaiting approval)
    suggestions = ReadingSuggestions(enabled=registry.workspace.reading_suggestions, api_key=settings.anthropic_api_key,
                                     gemini_api_key=getattr(settings, "gemini_api_key", ""),
                                     gemini_model=getattr(settings, "gemini_model", "gemini-3.8-flash"),
                                     **({"client_factory": suggestion_client} if suggestion_client else {}))

    def suggestion_view(record, service, available, why):
        return {"available": available, "reason": why, "label": suggestions.label, "provider": suggestions.provider, "version": service.current_version,
                "status": record["status"] if record else None, "model": record["model"] if record else None,
                "generated_at": record["generated_at"] if record else None,
                "suggestions": record["suggestions"] if record else [], "discarded": len(record["discarded"]) if record else 0}

    @app.get("/api/services/{service_id}/suggestions", dependencies=[Depends(admin)])
    async def reading_suggestions(service_id: str):
        """Model suggestions for the current version's unclear wording. Shown to reviewers only; never decides."""
        with db_factory() as db:
            service = db.get(Service, service_id)
            if service is None or service_id not in catalogue(db):
                raise HTTPException(404, "Service not found")
            available, why = suggestions.availability()
            return jsonable_encoder(suggestion_view(suggestions.get(service_id, service.current_version), service, available, why))

    @app.post("/api/services/{service_id}/suggestions", dependencies=[Depends(mutation)])
    async def suggest_readings(service_id: str):
        """Ask the configured model (Claude or Gemini) for suggested readings of the current version's unclear topics.
        Sends the provider's public terms (and nothing else) to that model's API. The result is stored in memory and changes nothing."""
        with db_factory() as db:
            service = db.get(Service, service_id)
            if service is None or service_id not in catalogue(db):
                raise HTTPException(404, "Service not found")
            current = version_row(db, service_id, service.current_version)
            if current is None:
                raise HTTPException(409, "These terms haven't been read yet")
            states = version_states(db, current)
            text, number = current.content, current.number
        if not any(state.status == "AMBIGUOUS" for state in states.values()):
            raise HTTPException(409, "Nothing in the current version is unclear")
        available, why = suggestions.availability()
        if not available:
            raise HTTPException(503, why)
        record = await asyncio.to_thread(suggestions.generate, service_id, number, text, states)
        with db_factory() as db:
            return jsonable_encoder(suggestion_view(record, db.get(Service, service_id), True, ""))

    @app.get("/api/rules", dependencies=[Depends(admin)])
    async def rules():
        with db_factory() as db:
            current = db.get(Rule, registry.rule.id)
            rows = db.scalars(select(RuleVersion).where(RuleVersion.rule_id == registry.rule.id).order_by(RuleVersion.version.desc()))
            return jsonable_encoder([{"rule_id": r.rule_id, "version": r.version, "summary": r.summary,
                                      "requirements": r.requirements, "created_at": r.created_at,
                                      "reason": r.reason, "created_by": r.created_by or "config",
                                      "current": bool(current and r.version == current.current_version)} for r in rows])

    @app.post("/api/rules", dependencies=[Depends(mutation)])
    async def change_rule(body: RuleInput):
        """Create the next rule version. Earlier versions never change, so past decisions stay explainable.
        Approvals are brought in line at once and held work is re-checked against the new version."""
        try:
            confidential = ConfidentialRequirements(training=body.training, retention_max_days=body.retention_max_days,
                                                    sharing=body.sharing, human_review=body.human_review,
                                                    residency=body.residency, secondary_use=body.secondary_use,
                                                    deletion=body.deletion, opt_out=body.opt_out)
        except ValueError as problem:
            raise HTTPException(422, str(problem)) from None
        if confidential.extended() and not registry.workspace.extended_dimensions:
            raise HTTPException(422, f"Requirements on {', '.join(confidential.extended())} are not enabled in this workspace "
                                     "(workspace.extended_dimensions, proposed and awaiting approval)")
        requirements = {"CONFIDENTIAL": {name: sorted(set(value)) if isinstance(value, list) else value
                                         for name, value in confidential.as_requirements().items()},
                        "PUBLIC": {"allow": body.public_allowed}}
        async with lock:
            with db_factory.begin() as db:
                rule = db.get(Rule, registry.rule.id)
                current = current_requirements(db, rule)
                approved_before = set(db.scalars(select(Service.id).where(Service.status == "APPROVED")))
                if current and same_rule(current.requirements, requirements):
                    raise HTTPException(409, "These requirements are the same as the current rule version")
                number = (db.scalar(select(func.max(RuleVersion.version)).where(RuleVersion.rule_id == rule.id)) or 0) + 1
                db.add(RuleVersion(rule_id=rule.id, version=number, requirements=requirements,
                                   summary=" ".join(body.summary.split()), reason=body.reason.strip(), created_by="dashboard"))
                db.flush()
                rule.current_version, rule.allow_public = number, body.public_allowed
                counts = apply_rule_change(db, rule, auto_authorize=registry.workspace.auto_authorize)
                db.flush()
                approved_after = set(db.scalars(select(Service.id).where(Service.status == "APPROVED")))
            resumed = queue.reconcile_waiting()
        integrations.after_rule_change(number, counts, sorted(approved_before - approved_after),
                                       sorted(approved_after - approved_before), resumed)
        return {"version": number, "approvals_withdrawn": counts["withdrawn"], "providers_approved": counts["approved"],
                "held_work_released": resumed or 0}

    def audit_rows(db, limit, *, with_events):
        """The newest tasks with what an auditor needs (and, for JSON, their events). Loads related rows in bulk."""
        tasks = list(db.scalars(select(Task).order_by(Task.created_at.desc(), Task.id.desc()).limit(limit + 1)))
        truncated, tasks = len(tasks) > limit, tasks[:limit]
        ids = [task.id for task in tasks]
        actors = {row.id: row for row in db.scalars(select(Actor))}
        workflows = {row.id: row for row in db.scalars(select(Workflow))}
        resources = {row.id: row for row in db.scalars(select(LiveResource))}
        services = {row.id: row for row in db.scalars(select(Service))}
        receipts, events = {}, {}
        for part in chunks([task.id for task in tasks if task.status == "DELIVERED"]):
            receipts.update({row.request_id: row for row in db.scalars(select(Receipt).where(Receipt.request_id.in_(part)))})
        for part in chunks(ids if with_events else []):
            for event in db.scalars(select(TaskEvent).where(TaskEvent.task_id.in_(part)).order_by(TaskEvent.id)):
                events.setdefault(event.task_id, []).append({
                    "at": iso(event.at), "status": event.status, "decision": event.decision, "reason": event.reason,
                    "policy_change_id": event.policy_change_id, "policy_version": event.policy_version,
                    "rule_version": event.rule_version, "trace": event.trace})
        rows = []
        for task in tasks:
            actor, workflow = actors.get(task.actor_id), workflows.get(task.workflow_id)
            resource, provider = resources.get(task.resource_id), services.get(task.provider_id)
            delivery = delivery_view(registry, task, provider, receipts.get(task.id))
            rows.append({
                "task_id": task.id, "created_at": iso(task.created_at), "updated_at": iso(task.updated_at),
                "actor_id": task.actor_id, "actor_name": actor.display_name if actor else task.actor_id,
                "workflow_id": task.workflow_id, "workflow_name": workflow.name if workflow else "",
                "document_id": task.resource_id, "document_title": resource.title if resource else task.resource_id,
                "classification": task.classification, "provider_id": task.provider_id,
                "provider_name": provider.name if provider else task.provider_id,
                "policy_version": task.policy_version, "rule_version": task.rule_version, "status": task.status,
                "decision": task.decision, "reason": task.reason, "delivered_at": iso(task.delivered_at),
                "handled_by": delivery["handled_by"] if delivery else None,
            } | ({"events": events.get(task.id, [])} if with_events else {}))
        return rows, truncated

    @app.get("/api/audit/export", dependencies=[Depends(admin)])
    def audit_export(format: Literal["csv", "json"] = "csv"):
        """Every task's decision, newest first (at most AUDIT_EXPORT_LIMIT), as a download for auditors."""
        exported = now()
        with db_factory() as db:
            rows, truncated = audit_rows(db, AUDIT_EXPORT_LIMIT, with_events=format == "json")
        name = f"privora-{registry.workspace.id}-audit-{exported.date().isoformat()}.{format}"
        headers = {"Content-Disposition": f'attachment; filename="{name}"',
                   "X-Privora-Export-Truncated": "true" if truncated else "false"}
        if format == "json":
            body = {"workspace": registry.workspace.id, "exported_at": iso(exported), "count": len(rows),
                    "limit": AUDIT_EXPORT_LIMIT, "truncated": truncated, "tasks": rows}
            return Response(json.dumps(body, ensure_ascii=False, indent=1), media_type="application/json", headers=headers)
        out = io.StringIO()
        writer = csv.writer(out, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
        writer.writerow(AUDIT_COLUMNS)
        for row in rows:
            writer.writerow([spreadsheet_safe(row[column]) for column in AUDIT_COLUMNS])
        # The byte-order mark makes Excel read the file as UTF-8.
        return Response(("\ufeff" + out.getvalue()).encode("utf-8"), media_type="text/csv; charset=utf-8", headers=headers)

    # ----------------------------------------------------------- mutations
    @app.post("/api/services/{service_id}/refresh", dependencies=[Depends(integrations.scoped("refresh"))])
    async def refresh_service(service_id: str):
        return await refresh(service_id)

    @app.post("/api/providers", dependencies=[Depends(mutation)])
    async def add_provider(body: ProviderInput):
        if registry.workspace.environment != "production":
            raise HTTPException(403, "Providers are added in Production. The Sandbox reads the Policy Sandbox site.")
        try:
            entered = start_url(body.address)
            url = str(permitted_url(str(entered), SiteScope(registrable_domain(entered.host))))
        except (DiscoveryError, FetchError, httpx.InvalidURL):
            raise HTTPException(422, "Enter a public website, like openai.com, or the https:// address of its terms.") from None
        name = " ".join(body.name.split())
        found = None
        if not body.exact and entered.path in {"", "/"}:
            # Only a homepage was given: find the document that governs customer content.
            try:
                found = await discover(body.address)
            except DiscoveryError as problem:
                raise HTTPException(422, str(problem)) from None
            if not found.confident:
                # Not sure which page is the policy: track nothing and let the person choose.
                return jsonable_encoder({"status": "NEEDS_CHOICE", "name": found.name, "discovery": found.public()})
            url, name = found.chosen.url, name or found.name
        url = canonical_address(url)
        if not name:
            label = registrable_domain(entered.host).split(".")[0]
            name = label[:1].upper() + label[1:]
        if len(name) < 2:
            raise HTTPException(422, "Give the provider a name")
        async with lock:
            with db_factory.begin() as db:
                watched = catalogue(db)
                key = address_key(url)
                matching = [item for item in db.scalars(select(LiveSource).order_by(LiveSource.service_id))
                            if address_key(item.configured_url) == key]
                same = next((item for item in matching if item.service_id in watched), matching[0] if matching else None)
                if same and same.service_id in watched:
                    raise HTTPException(409, f"Already watching this address as {watched[same.service_id].name}")
                if sum(1 for item in watched.values() if getattr(item, "added", False)) >= MAX_ADDED_PROVIDERS:
                    raise HTTPException(429, "Too many providers added")
                if same:
                    # Re-adding a removed provider resumes its history instead of starting a new one.
                    service = db.get(Service, same.service_id)
                    service.enabled, service.name, service_id = True, name, service.id
                else:
                    base = provider_id_base(name, entered.host)
                    service_id, number = base, 2
                    while db.get(Service, service_id) is not None or service_id in registered:
                        service_id, number = f"{base}-{number}", number + 1
                    db.add(Service(id=service_id, name=name, source=url, kind="PROVIDER"))
                    db.flush()
                    db.add(LiveSource(service_id=service_id, configured_url=url))
        result = await refresh(service_id)
        return jsonable_encoder({"id": service_id, "name": name, "policy_url": url, **result,
                                 "discovery": found.public() if found else None})

    @app.delete("/api/providers/{service_id}", dependencies=[Depends(mutation)])
    async def remove_provider(service_id: str):
        if service_id in registered:
            raise HTTPException(409, "This provider is defined in the workspace registry file")
        async with lock:
            with db_factory.begin() as db:
                service = db.get(Service, service_id)
                if service is None or not service.enabled or service.kind != "PROVIDER":
                    raise HTTPException(404, "Provider not found")
                # Stop monitoring but keep its versions and audit; adding the address again resumes them.
                service.enabled = False
        return {"status": "REMOVED"}

    @app.post("/api/services/{service_id}/review", dependencies=[Depends(mutation)])
    async def review(service_id: str, body: ReviewInput):
        async with lock:
            with db_factory.begin() as db:
                service = locked_service(db, service_id)
                if service is None or not service.enabled:
                    # A removed provider is no longer watched, so it cannot be approved.
                    raise HTTPException(404, "Service not found")
                source = db.get(LiveSource, service_id)
                if service.current_version != body.version:
                    raise HTTPException(409, "Review must reference the current policy version")
                if source and source.fetch_status != "OK":
                    raise HTTPException(409, "Refresh the policy successfully before reviewing it")
                db.add(LiveReview(service_id=service_id, version=body.version, applicability="VERIFIED",
                                  agreement=body.evidence.strip(), opt_out="ATTESTED", no_training=True))
                approve_current(db, service)
            queue.reconcile_waiting()
        integrations.after_review(service_id, body.version)
        return {"status": "APPROVED"}

    @app.post("/api/services/{service_id}/revoke", dependencies=[Depends(mutation)])
    async def revoke(service_id: str, body: RevokeInput):
        """Withdraw the approval of a service's current version. Confidential work to it waits again."""
        async with lock:
            with db_factory.begin() as db:
                service = locked_service(db, service_id)
                if service is None or service_id not in catalogue(db):
                    raise HTTPException(404, "Service not found")
                if service.current_version is None or service.approved_version != service.current_version:
                    raise HTTPException(409, "This service's current version is not approved, so there is nothing to withdraw")
                version = revoke_current(db, service)
                db.add(LiveReview(service_id=service_id, version=version.number, applicability="REVOKED",
                                  agreement=body.reason, opt_out="REVOKED", no_training=False))
            queue.reconcile_waiting()
        integrations.after_revoke(service_id, version.number)
        return {"status": "REVOKED", "version": version.number}

    def cancel_reason(request):
        return "CANCELLED_BY_AUTOMATION" if getattr(request.state, "token_name", None) else "CANCELLED_BY_REVIEWER"

    @app.post("/api/tasks/{task_id}/cancel", dependencies=[Depends(integrations.scoped("tasks:cancel"))])
    async def cancel(task_id: str, request: Request):
        async with lock:
            try:
                queue.cancel(task_id, reason=cancel_reason(request))
            except TaskError as error:
                raise HTTPException(409, str(error)) from None
        return {"status": "CANCELLED"}

    @app.post("/api/changes/{change_id}/cancel-held", dependencies=[Depends(integrations.scoped("tasks:cancel"))])
    async def cancel_held(change_id: int, request: Request):
        """Cancel every request this policy change is holding. Each is cancelled like a single cancel, with its own event."""
        async with lock:
            with db_factory() as db:
                if db.get(Change, change_id) is None:
                    raise HTTPException(404, "Policy change not found")
                ids = list(db.scalars(select(Task.id).where(Task.policy_change_id == change_id, Task.status == "WAITING_POLICY")))
            cancelled = 0
            for task_id in ids:
                with suppress(TaskError):  # it may have resumed or expired since the list was read
                    queue.cancel(task_id, reason=cancel_reason(request))
                    cancelled += 1
        return {"cancelled": cancelled}

    @app.post("/api/sandbox/reset", dependencies=[Depends(mutation)])
    async def reset_sandbox():
        """Between Sandbox testers: cancel every held request (reason SANDBOX_RESET), then read every service's terms
        again so a reset Policy Sandbox site is seen at once. Tasks and their events are kept; nothing is deleted."""
        if registry.workspace.environment != "sandbox":
            raise HTTPException(403, "Reset is available only in Sandbox workspaces")
        async with lock:
            with db_factory() as db:
                ids = list(db.scalars(select(Task.id).where(Task.status == "WAITING_POLICY")))
            cancelled = 0
            for task_id in ids:
                with suppress(TaskError):  # it may have resumed or expired since the list was read
                    queue.cancel(task_id, reason="SANDBOX_RESET")
                    cancelled += 1
        refreshed = {}
        for service_id in registered:
            try:
                refreshed[service_id] = (await refresh(service_id))["status"]
            except Exception as error:  # noqa: BLE001 - one unreadable service must not stop the reset
                LOG.warning("Reset: re-reading %s failed (%s)", service_id, type(error).__name__)
                refreshed[service_id] = "FETCH_FAILED"
        LOG.info("Sandbox reset: %s held requests cancelled", cancelled)
        return {"cancelled": cancelled, "refreshed": refreshed}

    @app.post("/api/workload/session", dependencies=[Depends(mutation)])
    async def start_workload(body: WorkloadInput | None = None):
        if registry.workspace.environment != "sandbox":
            raise HTTPException(404, "The simulated workload exists only in sandbox workspaces")
        with db_factory.begin() as db:
            session = active_session(db)
            if session is None:
                session = WorkloadSession(id=str(uuid4()), rate_per_min=(body or WorkloadInput()).rate_per_min)
                db.add(session)
                db.flush()
            return jsonable_encoder({"active": True, "session_id": session.id, "rate_per_min": session.rate_per_min,
                                     "started_at": session.started_at})

    @app.delete("/api/workload/session", dependencies=[Depends(mutation)])
    async def stop_workload():
        with db_factory.begin() as db:
            session = active_session(db)
            if session:
                session.stopped_at = now()
        return {"active": False}

    app.include_router(integrations.router(admin))
    register_integrations(app, settings=settings, registry=registry, db_factory=db_factory, admin=admin, mutation=mutation, schedule=schedule)
    return app


def app_factory():
    settings = LiveSettings.load()
    if not settings.registry_path:
        raise RuntimeError("Set LIVE_REGISTRY to this workspace's registry file")
    registry = load_registry(settings.registry_path)
    if registry.workspace.id != settings.workspace:
        raise RuntimeError("LIVE_WORKSPACE does not match the registry's workspace id")
    return create_app(settings, registry)


__all__ = ["create_app", "app_factory", "LiveIdentity", "Receipt"]
