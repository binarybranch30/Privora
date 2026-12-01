"""Integrations for one workspace instance: the event hub, automation tokens and the vendor-notice inbox.

Everything here is optional and off by default (`LIVE_EVENT_HUB`, `LIVE_AUTOMATION_TOKENS`, `LIVE_NOTICES`).
With all three off, the instance behaves exactly as before: no events, bearer tokens refused on the
dashboard API, `/api/notices` answers 404, and `LIVE_ALERT_WEBHOOK` works as it always did.

Nothing in this module takes part in a decision. Events are built from committed state after the
decision path has finished; tokens can read, trigger a re-read, ask for a review or cancel held work,
and nothing else; a notice triggers a re-read and a preview that never touches tasks or approvals.
"""
import asyncio
import logging
from contextlib import suppress
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from . import tokens as automation
from .alerts import HoldAlerts, state_text
from .claims import LABELS
from .db import Change, Service, Version
from .events import EventHub, Webhook, delivery_rows, last_delivery, parse_webhooks
from .models import Task, TaskEvent
from .notices import ImapPoller, NoticeInbox, NoticeInput, parse_senders

LOG = logging.getLogger(__name__)
PUMP_SECONDS = 2
OFF_TOKENS = "Automation tokens are off in this workspace (set LIVE_AUTOMATION_TOKENS=on)"
OFF_NOTICES = "The vendor-notice inbox is off in this workspace (set LIVE_NOTICES=on)"
OFF_HUB = "The event hub is off in this workspace (set LIVE_EVENT_HUB=on)"
# Dashboard paths a token may never read, whatever its scopes: token management and integration settings.
TOKEN_FORBIDDEN_PATHS = ("/api/integrations", "/api/tokens", "/api/session")


class TestInput(BaseModel):
    target: Annotated[str, Field(min_length=1, max_length=40)]


class TokenInput(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=60)]
    scopes: Annotated[list[Annotated[str, Field(max_length=24)]], Field(min_length=1, max_length=8)]


class ReviewRequestInput(BaseModel):
    note: Annotated[str, Field(max_length=500)] = ""


def plural(count, word):
    return f"{count} {word}{'' if count == 1 else 's'}"


class Integrations:
    def __init__(self, settings, registry, db_factory, *, queue, catalogue, refresh, fetch, has_session,
                 mutation_header, transport=None):
        self.settings, self.registry, self.db_factory = settings, registry, db_factory
        self.queue, self.catalogue, self.refresh, self.fetch = queue, catalogue, refresh, fetch
        self.has_session, self.mutation_header = has_session, mutation_header
        self.workspace = registry.workspace.id
        self.webhooks = parse_webhooks(settings.webhooks)
        if settings.alert_webhook:
            self.webhooks += (Webhook("alert-webhook", settings.alert_webhook, frozenset({"work.held"}), legacy=True),)
        self.hub = None
        self.alerts = None
        if settings.event_hub:
            self.hub = EventHub(workspace=self.workspace, dashboard_url=settings.dashboard_url, webhooks=self.webhooks,
                                db_factory=db_factory, transport=transport)
            # The first time a policy change holds work becomes the work.held event (the old alert's message).
            self.alerts = HoldAlerts(None, workspace=self.workspace, dashboard_url=settings.dashboard_url,
                                     publish=self._held)
        self.inbox = None
        self.poller = None
        if settings.notices:
            self.inbox = NoticeInbox(registry=registry, db_factory=db_factory, catalogue=catalogue, refresh=refresh,
                                     fetch=fetch, senders=parse_senders(settings.notice_senders),
                                     publish=self.publish, link=self.link, allowed_hosts=settings.policy_hosts)
            if settings.notice_imap_url:
                self.poller = ImapPoller(settings.notice_imap_url, self._from_mailbox, seconds=settings.notice_imap_seconds)
        self.cursor = None
        self.background = []

    # ------------------------------------------------------------ lifecycle
    def link(self, *parts):
        base = (self.settings.dashboard_url or "").rstrip("/")
        return f"{base}/#/{self.workspace}/" + "/".join(str(part) for part in parts) if base else None

    async def start(self, schedule=True):
        if self.hub is not None:
            await self.hub.start()
            with self.db_factory() as db:
                self.cursor = db.scalar(select(func.max(TaskEvent.id))) or 0
                self.alerts.prime(db)
            if schedule:
                self.background.append(asyncio.create_task(self._pump_loop()))
        if self.poller is not None and schedule:
            self.background.append(asyncio.create_task(self.poller.run()))

    async def stop(self):
        for task in self.background:
            task.cancel()
        for task in self.background:
            with suppress(asyncio.CancelledError, Exception):
                await task
        self.background.clear()
        if self.hub is not None:
            await self.hub.stop()

    def publish(self, event_type, data, link=None):
        """Never raises: events are reports, and reporting must not affect what is reported."""
        if self.hub is None:
            return None
        try:
            return self.hub.publish(event_type, data, link)
        except Exception as error:  # noqa: BLE001
            LOG.warning("Event %s was not published (%s)", event_type, type(error).__name__)
            return None

    def _safely(self, build, *args):
        if self.hub is None:
            return
        try:
            build(*args)
        except Exception as error:  # noqa: BLE001 - building an event must never break the request that caused it
            LOG.warning("Event for %s was not built (%s)", getattr(build, "__name__", "event"), type(error).__name__)

    # ------------------------------------------------------------ automation tokens
    def _authorize(self, request, scope):
        token = automation.bearer(request)
        refusal = None
        with self.db_factory() as db:
            try:
                row = automation.authorize(db, token, scope, method=request.method, path=request.url.path)
                request.state.token_name, request.state.token_id = row.name, row.id
            except automation.TokenError as error:
                refusal = error
            db.commit()         # a refusal of a known token is recorded too
        if refusal is not None:
            headers = {"WWW-Authenticate": "Bearer"} if refusal.status == 401 else None
            raise HTTPException(refusal.status, str(refusal), headers=headers)

    def token_read(self, request):
        """For the dashboard's GET routes: True when a bearer token with the read scope is presented.
        Returns False when there is no token to consider; raises 401/403 for a bad or under-scoped one."""
        if not self.settings.automation_tokens or request.method != "GET" or not automation.bearer(request):
            return False
        if request.url.path.startswith(TOKEN_FORBIDDEN_PATHS):
            raise HTTPException(403, "Tokens can't read integration settings; sign in")
        self._authorize(request, "read")
        return True

    def scoped(self, scope):
        """A mutation a signed-in administrator (with the mutation header) or a token with `scope` may make."""
        def dependency(request: Request):
            request.state.token_name = None
            if self.has_session(request):
                if request.headers.get(self.mutation_header) != "1":
                    raise HTTPException(403, "Mutation header required")
                return
            if not self.settings.automation_tokens or not automation.bearer(request):
                raise HTTPException(401, "Sign in to this workspace")
            self._authorize(request, scope)
        return dependency

    def session_only(self, request: Request):
        if not self.has_session(request):
            if self.settings.automation_tokens and automation.bearer(request):
                raise HTTPException(403, "Tokens can't read or change integration settings; sign in")
            raise HTTPException(401, "Sign in to this workspace")

    def session_mutation(self, request: Request):
        self.session_only(request)
        if request.headers.get(self.mutation_header) != "1":
            raise HTTPException(403, "Mutation header required")

    # ------------------------------------------------------------ events from the decision paths
    def _held(self, message):
        data = {key: message[key] for key in ("provider", "change", "held_tasks", "text")}
        self.publish("work.held", data, message["link"])

    def _service(self, db, service_id):
        service = db.get(Service, service_id)
        return {"id": service_id, "name": service.name if service else service_id}

    def after_refresh(self, service_id, result, before):
        """Called after a read of a service's terms has committed (and held work was re-checked)."""
        self._safely(self._after_refresh, service_id, result, before)

    def _after_refresh(self, service_id, result, before):
        if result.get("status") == "OK" and not result.get("change_id"):
            return                                          # read again, nothing new: the common case
        with self.db_factory() as db:
            who, service = self._service(db, service_id), db.get(Service, service_id)
            if result.get("status") != "OK":
                if before.get("fetch_status") != result.get("status"):
                    self.publish("policy.unreadable", {
                        "service": who, "status": result.get("status"), "last_read": service.last_checked if service else None,
                        "grace_seconds": self.registry.workspace.stale_seconds,
                        "text": f"Privora can't read {who['name']}'s terms ({result.get('status')}). It keeps deciding on the "
                                f"last version it read for up to {self.registry.workspace.stale_seconds} seconds; after that "
                                f"confidential work to {who['name']} waits."}, self.link("services", service_id))
                return
            change = db.get(Change, result["change_id"]) if result.get("change_id") else None
            if change is None or service is None:
                return
            version, previous = db.get(Version, change.version_id), db.get(Version, change.previous_id) if change.previous_id else None
            held = db.scalar(select(func.count()).select_from(Task).where(Task.provider_id == service_id,
                                                                         Task.status == "WAITING_POLICY"))
            what = [{"dimension": item["dimension"], "topic": LABELS.get(item["dimension"], item["dimension"]),
                     "before": state_text(item["dimension"], item.get("before")),
                     "after": state_text(item["dimension"], item.get("after")),
                     "quotes": list(((item.get("after") or {}).get("quotes") or (item.get("after") or {}).get("ambiguous") or []))[:2]}
                    for item in change.clauses or []]
            brief = {"id": change.id, "version": version.number if version else None,
                     "previous_version": previous.number if previous else None, "relevance": change.relevance,
                     "enforcement": change.enforcement, "reason": change.reason}
            link = self.link("changes", change.id)
            summary = "; ".join(f"{item['topic']}: {item['before']} → {item['after']}" for item in what)
            if previous is not None:
                outcome = ("Confidential work to it now waits for review." if service.status != "APPROVED"
                           else "It still meets your rule.")
                self.publish("policy.changed", {
                    "service": who, "change": brief, "what_changed": what, "status": service.status, "held_tasks": held,
                    "text": f"{who['name']}'s terms changed (version {brief['version']}). "
                            f"{summary + '. ' if summary else 'The wording changed but not its meaning. '}{outcome}"}, link)
            if change.enforcement == "REVIEW_REQUIRED":       # a new version that needs a person's review
                self.publish("review.needed", {
                    "service": who, "version": brief["version"], "change_id": change.id, "reason": change.reason,
                    "requested_by": None,
                    "text": f"{who['name']}'s terms (version {brief['version']}) need a review before confidential work "
                            f"is sent there ({change.reason})."}, link)
            if service.status == "APPROVED" and before.get("status") == "REVIEW_REQUIRED":
                self.publish("review.approved", {
                    "service": who, "version": brief["version"], "origin": service.approval_origin, "change_id": change.id,
                    "text": f"{who['name']}'s terms (version {brief['version']}) are approved again "
                            f"({'they meet your rule' if service.approval_origin == 'AUTO' else 'same meaning as an approved version'})."},
                    link)

    def after_review(self, service_id, version):
        def build():
            with self.db_factory() as db:
                who = self._service(db, service_id)
            self.publish("review.approved", {
                "service": who, "version": version, "origin": "ADMIN_REVIEW", "change_id": None,
                "text": f"A reviewer approved {who['name']}'s terms (version {version}) with written evidence."},
                self.link("services", service_id))
        self._safely(build)

    def after_revoke(self, service_id, version):
        def build():
            with self.db_factory() as db:
                who = self._service(db, service_id)
            self.publish("approval.withdrawn", {
                "service": who, "version": version, "by": "reviewer",
                "text": f"A reviewer withdrew the approval of {who['name']}'s terms (version {version}). "
                        f"Confidential work to {who['name']} waits again."}, self.link("services", service_id))
        self._safely(build)

    def after_rule_change(self, version, counts, withdrawn, approved, released):
        def build():
            with self.db_factory() as db:
                names = {service_id: self._service(db, service_id) for service_id in set(withdrawn) | set(approved)}
            self.publish("rule.changed", {
                "version": version, "approvals_withdrawn": counts.get("withdrawn", 0),
                "providers_approved": counts.get("approved", 0), "held_work_released": released or 0,
                "text": f"The rule is now version {version}: {plural(counts.get('withdrawn', 0), 'approval')} withdrawn, "
                        f"{plural(counts.get('approved', 0), 'provider')} approved, {plural(released or 0, 'held task')} released."},
                self.link("rules"))
            for service_id in withdrawn:
                who = names[service_id]
                self.publish("approval.withdrawn", {
                    "service": who, "version": None, "by": "rule", "rule_version": version,
                    "text": f"{who['name']}'s terms no longer meet rule version {version}, so their automatic approval "
                            f"was withdrawn. Confidential work to {who['name']} waits."}, self.link("services", service_id))
        self._safely(build)

    def after_autopilot(self, session):
        if session.get("decision") != "BLOCK":
            return

        def build():
            self.publish("autopilot.blocked", {
                "session": session["id"], "destination": session.get("destination"), "agent": session.get("agent"),
                "findings": session.get("findings"), "by_category": session.get("by_category"),
                "enforcement": "preview",
                "text": f"Privacy Autopilot (preview) would block a payload: {plural(session.get('findings') or 0, 'finding')}. "
                        "This is a preview; agent traffic is not affected."}, self.link("autopilot"))
        self._safely(build)

    async def pump_once(self):
        """Turn newly persisted task events into work.released and work.blocked events, grouped per pass."""
        if self.hub is None or self.cursor is None:
            return 0
        with self.db_factory() as db:
            rows = db.execute(select(TaskEvent.id, TaskEvent.status, TaskEvent.reason, TaskEvent.policy_change_id,
                                     Task.id, Task.provider_id)
                              .join(Task, Task.id == TaskEvent.task_id)
                              .where(TaskEvent.id > self.cursor, TaskEvent.status.in_(("RESUMED", "BLOCKED")))
                              .order_by(TaskEvent.id).limit(2000)).all()
            if not rows:
                latest = db.scalar(select(func.max(TaskEvent.id))) or self.cursor
                self.cursor = max(self.cursor, latest)
                return 0
            self.cursor = rows[-1][0]
            groups = {}
            for _, status, reason, change_id, task_id, provider_id in rows:
                key = (status, provider_id, change_id if status == "RESUMED" else reason)
                groups.setdefault(key, []).append(task_id)
            names = {provider_id: self._service(db, provider_id) for _, provider_id, _ in groups}
        for (status, provider_id, detail), task_ids in groups.items():
            who = names[provider_id]
            if status == "RESUMED":
                self.publish("work.released", {
                    "provider": who, "change": {"id": detail} if detail else None, "released": len(task_ids),
                    "tasks": task_ids[:20],
                    "text": f"Privora released {plural(len(task_ids), 'held task')} for {who['name']}; they are being delivered."},
                    self.link("changes", detail) if detail else self.link("services", provider_id))
            else:
                self.publish("work.blocked", {
                    "provider": who, "reason": detail, "blocked": len(task_ids), "tasks": task_ids[:20],
                    "text": f"Privora blocked {plural(len(task_ids), 'task')} for {who['name']} ({detail})."},
                    self.link("activity"))
        return len(rows)

    async def _pump_loop(self):
        while True:
            await asyncio.sleep(PUMP_SECONDS)
            try:
                await self.pump_once()
            except Exception as error:  # noqa: BLE001
                LOG.warning("Event pump pass failed (%s)", type(error).__name__)

    async def _from_mailbox(self, notice):
        await self.inbox.receive(notice, source="IMAP", submitted_by="imap")

    # ------------------------------------------------------------ read model
    def overview(self):
        with self.db_factory() as db:
            hooks = [{"name": hook.name, "host": hook.host, "events": sorted(hook.events),
                      "signed": bool(hook.secret), "last": last_delivery(db, hook.name)} for hook in self.webhooks]
            listed = [automation.view(row) for row in automation.active(db)]
            deliveries = delivery_rows(db, 50)
        return {"webhooks": hooks, "tokens": listed,
                "email": {"configured": bool(self.settings.smtp_url)},
                "voice": {"configured": bool(self.settings.elevenlabs_api_key)},
                "deliveries": deliveries,
                "event_hub": {"enabled": self.hub is not None},
                "automation_tokens": {"enabled": bool(self.settings.automation_tokens), "scopes": list(automation.SCOPES)},
                "notices": {"enabled": self.inbox is not None, "imap": self.poller is not None}}

    # ------------------------------------------------------------ routes
    def router(self, admin):
        """Routes added to the instance. `admin` is the app's read dependency (a session, or a read-scoped token)."""
        router = APIRouter()

        @router.get("/api/integrations", dependencies=[Depends(self.session_only)])
        async def integrations() -> dict[str, Any]:
            return jsonable_encoder(self.overview())

        @router.post("/api/integrations/test", dependencies=[Depends(self.session_mutation)])
        async def send_test(body: TestInput):
            if self.hub is None:
                raise HTTPException(409, OFF_HUB)
            try:
                result = await self.hub.send_test(body.target)
            except KeyError:
                raise HTTPException(404, "No webhook has that name") from None
            return {"delivered": result["delivered"], "status": result["status"], "error": result["error"]}

        @router.get("/api/tokens", dependencies=[Depends(self.session_only)])
        async def list_tokens():
            with self.db_factory() as db:
                return jsonable_encoder([automation.view(row) for row in automation.active(db)])

        @router.get("/api/tokens/uses", dependencies=[Depends(self.session_only)])
        async def token_uses(limit: int = 100, token: str | None = None):
            with self.db_factory() as db:
                return jsonable_encoder(automation.uses(db, limit, token))

        @router.post("/api/tokens", dependencies=[Depends(self.session_mutation)])
        async def create_token(body: TokenInput):
            if not self.settings.automation_tokens:
                raise HTTPException(403, OFF_TOKENS)
            try:
                with self.db_factory.begin() as db:
                    row, plaintext = automation.issue(db, body.name, body.scopes)
                    created = automation.view(row)
            except automation.TokenError as error:
                raise HTTPException(error.status, str(error)) from None
            return jsonable_encoder(created | {"token": plaintext,
                                               "note": "Copy the token now: it is stored only as a hash and can't be shown again."})

        @router.delete("/api/tokens/{token_id}", dependencies=[Depends(self.session_mutation)])
        async def revoke_token(token_id: str):
            try:
                with self.db_factory.begin() as db:
                    automation.revoke(db, token_id)
            except automation.TokenError as error:
                raise HTTPException(error.status, str(error)) from None
            return {"id": token_id, "status": "REVOKED"}

        @router.post("/api/services/{service_id}/review-request", dependencies=[Depends(self.scoped("review:request"))])
        async def request_review(service_id: str, request: Request, body: ReviewRequestInput | None = None):
            """Ask for a person to review a service's current terms. Changes nothing; publishes review.needed."""
            with self.db_factory() as db:
                service = db.get(Service, service_id)
                if service is None or service_id not in self.catalogue(db):
                    raise HTTPException(404, "Service not found")
                version, status = service.current_version, service.status
            by = getattr(request.state, "token_name", None) or "admin"
            note = " ".join((body.note if body else "").split())[:300]
            published = self.publish("review.needed", {
                "service": {"id": service_id, "name": service.name}, "version": version, "change_id": None,
                "reason": "REVIEW_REQUESTED", "requested_by": by, "status": status, "note": note or None,
                "text": f"{by} asked for a review of {service.name}'s terms (version {version})."
                        + (f" Note: {note}" if note else "")}, self.link("services", service_id))
            return {"requested": True, "service": service_id, "version": version, "status": status,
                    "published": published is not None}

        @router.post("/api/notices", dependencies=[Depends(self.scoped("refresh"))])
        async def receive_notice(body: NoticeInput, request: Request):
            if self.inbox is None:
                raise HTTPException(404, OFF_NOTICES)
            by = getattr(request.state, "token_name", None) or "admin"
            return jsonable_encoder(await self.inbox.receive(body, source="API", submitted_by=by))

        @router.get("/api/notices", dependencies=[Depends(admin)])
        async def notices(limit: int = 50):
            if self.inbox is None:
                raise HTTPException(404, OFF_NOTICES)
            with self.db_factory() as db:
                return jsonable_encoder(self.inbox.recent(db, limit))

        @router.get("/api/notices/upcoming", dependencies=[Depends(admin)])
        async def upcoming():
            if self.inbox is None:
                raise HTTPException(404, OFF_NOTICES)
            with self.db_factory() as db:
                return jsonable_encoder({"upcoming": self.inbox.upcoming(db)})

        @router.get("/api/notices/{notice_id}", dependencies=[Depends(admin)])
        async def notice(notice_id: str):
            if self.inbox is None:
                raise HTTPException(404, OFF_NOTICES)
            from .notices import VendorNotice
            with self.db_factory() as db:
                row = db.get(VendorNotice, notice_id)
                if row is None:
                    raise HTTPException(404, "Notice not found")
                return jsonable_encoder(self.inbox.view(db, row) | {"body": row.body})

        return router
