"""Outgoing integrations: email (I5), spoken alerts (I6), the read-only voice agent (I7), Slack (I9) and exports (I10).

`register(app, ...)` is called once from `create_app`. Every integration is off until its settings are in the
workspace env file, and none of them can change a decision: they read the instance's own read models and the
database, and anything that would approve goes through the dashboard with a signed-in person.
"""
import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from . import _events, config
from .email import EmailService, MailError, NotConfigured
from .exports import DecisionLog, evidence_pack
from .readmodel import Endpoints
from .slack import SignatureError, SlackService
from .voice import Alerts, Speech, VoiceError
from .voice_agent import TOOLS, VoiceAgentTools

LOG = logging.getLogger(__name__)
load_settings = config.load  # tests replace this


class ChangeRef(BaseModel):
    change_id: Annotated[int, Field(ge=1)]


@dataclass
class Context:
    settings: config.IntegrationSettings
    registry: Any
    db_factory: Any
    endpoints: Endpoints


class Integrations:
    def __init__(self, ctx, *, schedule=True):
        self.ctx, self.schedule = ctx, schedule
        self.email = EmailService(ctx)
        self.speech = Speech(ctx.settings)
        self.alerts = Alerts(ctx, self.speech)
        self.agent = VoiceAgentTools(ctx)
        self.slack = SlackService(ctx, self.email)
        self.decisions = DecisionLog(ctx)
        self.queue: asyncio.Queue | None = None
        self.loop = None
        self.tasks = []
        self.running = False

    def set_transport(self, transport):
        """One HTTP transport for every outgoing call (tests use httpx.MockTransport)."""
        self.speech.transport = self.slack.transport = self.decisions.transport = transport

    # ------------------------------------------------------------ events
    def handle(self, event):
        """The hub calls this synchronously; it only enqueues, so a slow integration never delays anyone."""
        if not self.running or not isinstance(event, dict):
            return None
        if event.get("workspace") not in (None, self.ctx.settings.workspace):
            return None
        try:
            try:
                same_loop = asyncio.get_running_loop() is self.loop
            except RuntimeError:
                same_loop = False
            if same_loop:
                self.queue.put_nowait(event)
            else:  # published from another thread (a worker or a receiver callback)
                self.loop.call_soon_threadsafe(self.queue.put_nowait, event)
        except (RuntimeError, asyncio.QueueFull):
            LOG.warning("Integration event dropped (queue full or stopped)")
        return None

    async def dispatch(self, event):
        try:
            self.alerts.on_event(event)
        except Exception as error:  # noqa: BLE001
            LOG.warning("Spoken alert for %s failed (%s)", event.get("type"), type(error).__name__)
        for name, handler in (("email", self.email.on_event), ("slack", self.slack.on_event)):
            try:
                await handler(event)
            except (MailError, NotConfigured, ConnectionError, LookupError) as error:
                LOG.warning("%s for %s failed: %s", name, event.get("type"), error)
            except Exception as error:  # noqa: BLE001 - an integration must never stop the others
                LOG.warning("%s for %s failed (%s)", name, event.get("type"), type(error).__name__)

    async def consume(self):
        while True:
            event = await self.queue.get()
            await self.dispatch(event)
            self.queue.task_done()

    async def settle(self):
        """Wait until every queued event and follow-up has been handled (tests and shutdown)."""
        if self.queue is not None:
            await self.queue.join()
        await self.slack.drain()

    async def start(self):
        self.loop = asyncio.get_running_loop()
        self.queue = asyncio.Queue(maxsize=1000)
        self.running = True
        _events.subscribe(self.handle)
        self.tasks = [asyncio.create_task(self.consume())]
        if self.schedule and self.ctx.settings.email_ready and self.ctx.settings.email_schedule:
            self.tasks.append(asyncio.create_task(self.email.scheduler()))
        if self.schedule and self.decisions.enabled:
            self.tasks.append(asyncio.create_task(self.decisions.run()))

    async def stop(self):
        self.running = False
        if _events.unsubscribe is not None:
            with suppress(Exception):
                _events.unsubscribe(self.handle)
        with suppress(Exception):
            await asyncio.wait_for(self.settle(), timeout=5)
        for task in self.tasks:
            task.cancel()
        for task in self.tasks:
            with suppress(asyncio.CancelledError, Exception):
                await task
        self.tasks = []


def register(app, *, settings, registry, db_factory, admin, mutation, schedule=True):
    """Add the integration routes and background work to one workspace instance."""
    ctx = Context(load_settings(settings), registry, db_factory, Endpoints(app))
    hub = Integrations(ctx, schedule=schedule)
    app.state.outbound = hub  # A's Integrations object owns app.state.integrations

    original = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application):
        async with original(application) as state:
            await hub.start()
            try:
                yield state
            finally:
                await hub.stop()

    app.router.lifespan_context = lifespan
    signed_in, changing = [Depends(admin)], [Depends(mutation)]

    # ------------------------------------------------------------- email (I5)
    async def mail(action):
        try:
            return jsonable_encoder({"sent": await action()})
        except NotConfigured as problem:
            raise HTTPException(409, str(problem)) from None
        except MailError as problem:
            raise HTTPException(502, str(problem)) from None

    @app.get("/api/integrations/email", dependencies=signed_in)
    async def email_status():
        return jsonable_encoder(hub.email.status())

    @app.post("/api/integrations/email/test", dependencies=changing)
    async def email_test():
        return await mail(hub.email.test)

    @app.post("/api/integrations/email/digest", dependencies=changing)
    async def email_digest():
        return await mail(hub.email.digest)

    @app.post("/api/integrations/email/weekly", dependencies=changing)
    async def email_weekly():
        return await mail(hub.email.weekly)

    @app.post("/api/integrations/email/review-request", dependencies=changing)
    async def email_review_request(body: ChangeRef):
        return await mail(lambda: hub.email.review_request(body.change_id, force=True))

    @app.post("/api/integrations/email/blast-notice", dependencies=changing)
    async def email_blast_notice(body: ChangeRef):
        return await mail(lambda: hub.email.blast_notices(body.change_id, force=True))

    # ------------------------------------------------------------- voice (I6)
    @app.get("/api/integrations/voice", dependencies=signed_in)
    async def voice_status(limit: int = 20):
        return jsonable_encoder(hub.alerts.status() | {"alerts": await hub.alerts.listing(max(1, min(limit, 50)))})

    @app.get("/api/integrations/voice/brief", dependencies=signed_in)
    async def voice_brief():
        return jsonable_encoder(await hub.alerts.brief())

    @app.get("/api/integrations/voice/audio/{clip_id}", dependencies=signed_in)
    async def voice_audio(clip_id: str):
        text = await hub.alerts.text_for(clip_id)
        if text is None:
            raise HTTPException(404, "No such alert")
        try:
            audio = await hub.speech.audio(text)
        except VoiceError as problem:
            raise HTTPException(problem.status, str(problem)) from None
        return Response(audio, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=86400"})

    # ------------------------------------------------------- voice agent (I7)
    @app.get("/api/voice-agent/tools")
    async def voice_agent_tools(request: Request):
        hub.agent.authorize(request)
        return {"read_only": True, "tools": list(TOOLS), "approvals": "dashboard only"}

    @app.post("/api/voice-agent/tools/{name}")
    async def voice_agent_call(name: str, request: Request):
        hub.agent.authorize(request)
        try:
            body = await request.json() if await request.body() else {}
        except ValueError:
            raise HTTPException(422, "Send a JSON object") from None
        return jsonable_encoder(await hub.agent.run(name, body))

    # ------------------------------------------------------------- Slack (I9)
    @app.get("/api/integrations/slack", dependencies=signed_in)
    async def slack_status():
        return jsonable_encoder({"configured": hub.slack.enabled, "interactive": hub.slack.interactive,
                                 "posted": sorted(hub.slack.posted), "actions": hub.slack.history()})

    @app.post("/api/integrations/slack/post", dependencies=changing)
    async def slack_post(body: ChangeRef):
        try:
            return {"posted": await hub.slack.post_change(body.change_id, force=True)}
        except LookupError as problem:
            raise HTTPException(409, str(problem)) from None
        except ConnectionError as problem:
            raise HTTPException(502, str(problem)) from None

    @app.post("/api/integrations/slack/actions")
    async def slack_actions(request: Request):
        if not hub.slack.interactive:
            raise HTTPException(404, "Not found")
        body = await request.body()
        try:
            entry = await hub.slack.interaction(request.headers, body)
        except SignatureError:
            raise HTTPException(401, "Slack signature did not verify") from None
        except ValueError as problem:
            raise HTTPException(400, str(problem)) from None
        return Response(status_code=200) if entry is None else jsonable_encoder({"ok": True, "recorded": entry["action"]})

    # ----------------------------------------------------------- exports (I10)
    @app.get("/api/integrations/exports", dependencies=signed_in)
    async def exports_status():
        return jsonable_encoder({"decision_log": hub.decisions.status()})

    @app.get("/api/integrations/exports/evidence-pack", dependencies=signed_in)
    async def exports_evidence_pack():
        name, data = await evidence_pack(ctx)
        return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'})

    return hub
