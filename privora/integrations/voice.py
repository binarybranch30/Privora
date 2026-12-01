"""I6 · Spoken alerts and a 20-second briefing through ElevenLabs text-to-speech.

Sentences come from `text.py` (stored fields only). Audio is cached on disk by a digest of (voice, model, sentence),
so the same sentence is never paid for twice, and each alert keeps a stable clip ID. Policy changes are read from the
database, so they are announced even before the event hub is merged; other hub events are kept in memory.
"""
import asyncio
import hashlib
import logging
import os
import re
import tempfile
from collections import OrderedDict

import httpx
from ..db import Change, Service
from .text import brief_sentence, change_sentence, event_sentence
from . import _events

LOG = logging.getLogger(__name__)
API = "https://api.elevenlabs.io/v1/text-to-speech/{voice}"
TIMEOUT_SECONDS = 20
MAX_AUDIO_BYTES = 3_000_000
CLIP_ID = re.compile(r"^(change-[0-9]{1,12}|event-[A-Za-z0-9_.:-]{1,80}|brief-[0-9a-f]{16})$")
SPOKEN_EVENTS = {"policy.unreadable", "work.blocked", "work.released", "review.approved", "approval.withdrawn",
                 "rule.changed", "autopilot.blocked", "notice.received", "test", "work.overdue", "work.stopped",
                 "work.fallback", "work.briefing"}


class VoiceError(Exception):
    """Speech couldn't be produced. The message is safe to show: it never contains the key."""

    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


class Speech:
    def __init__(self, settings, *, transport=None):
        self.settings = settings
        self.transport = transport
        self.locks: dict[str, asyncio.Lock] = {}
        self.calls = 0  # requests actually sent to ElevenLabs (tests and the status page)

    def key(self, text):
        material = "\x1f".join([self.settings.elevenlabs_voice_id, self.settings.elevenlabs_model, text])
        return hashlib.sha256(material.encode()).hexdigest()

    def path(self, text):
        return self.settings.cache_dir() / f"{self.key(text)}.mp3"

    async def audio(self, text):
        """MP3 bytes for a sentence, from the cache or ElevenLabs. Concurrent requests for one sentence pay once."""
        if not self.settings.voice_ready:
            raise VoiceError("Spoken alerts need ELEVENLABS_API_KEY in the workspace env file", status=409)
        target = self.path(text)
        if target.is_file():
            return target.read_bytes()
        lock = self.locks.setdefault(target.name, asyncio.Lock())
        async with lock:
            if target.is_file():
                return target.read_bytes()
            data = await self.synthesize(text)
            target.parent.mkdir(parents=True, exist_ok=True)
            handle, temporary = tempfile.mkstemp(dir=target.parent, suffix=".part")
            with os.fdopen(handle, "wb") as out:
                out.write(data)
            os.replace(temporary, target)
        self.locks.pop(target.name, None)
        return data

    async def synthesize(self, text):
        self.calls += 1
        url = API.format(voice=self.settings.elevenlabs_voice_id)
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, transport=self.transport) as client:
                response = await client.post(url, params={"output_format": "mp3_44100_128"},
                                             headers={"xi-api-key": self.settings.elevenlabs_api_key, "accept": "audio/mpeg"},
                                             json={"text": text, "model_id": self.settings.elevenlabs_model})
        except httpx.HTTPError as error:
            LOG.warning("ElevenLabs request failed (%s)", type(error).__name__)
            raise VoiceError("ElevenLabs couldn't be reached") from None
        if response.status_code in (401, 403):
            raise VoiceError("ElevenLabs refused the API key")
        if response.status_code == 429:
            raise VoiceError("ElevenLabs is rate limiting this key; try again shortly", status=503)
        if response.status_code >= 400:
            raise VoiceError(f"ElevenLabs returned an error (HTTP {response.status_code})")
        kind = response.headers.get("content-type", "")
        if not kind.startswith(("audio/", "application/octet-stream")) or not response.content:
            raise VoiceError("ElevenLabs returned something other than audio")
        if len(response.content) > MAX_AUDIO_BYTES:
            raise VoiceError("ElevenLabs returned more audio than expected")
        return response.content


class Alerts:
    """Which clips exist and what each says."""

    def __init__(self, ctx, speech, *, recent=100):
        self.ctx, self.speech = ctx, speech
        self.events: OrderedDict[str, dict] = OrderedDict()
        self.briefs: OrderedDict[str, str] = OrderedDict()
        self.spoken: OrderedDict[str, str] = OrderedDict()
        self.recent = recent

    def on_event(self, event):
        kind = event.get("type")
        data = _events.normalise(event)
        if kind in {"policy.changed", "work.held"} and isinstance(data.get("change_id"), int):
            return  # read from the database as change-<id>, so it is never announced twice
        if kind not in SPOKEN_EVENTS or not event.get("id"):
            return
        clip = "event-" + re.sub(r"[^A-Za-z0-9_.:-]", "", str(event["id"]))[:80]
        service_id = data.get("service_id") or data.get("provider_id")
        name = None
        if service_id:
            with self.ctx.db_factory() as db:
                service = db.get(Service, str(service_id))
                name = service.name if service else None
        self.events[clip] = {"id": clip, "kind": kind, "at": event.get("at"),
                             "text": event_sentence(dict(event, data=data), service_name=name),
                             "link": event.get("link")}
        while len(self.events) > self.recent:
            self.events.popitem(last=False)

    def change_clip(self, change):
        """A clip for a change brief. Its sentence is fixed the first time it is built, so one alert is one sentence
        (paid for once) even as the number of held requests grows afterwards."""
        clip = f"change-{change['id']}"
        if clip not in self.spoken:
            self.spoken[clip] = change_sentence(change)
            while len(self.spoken) > 500:
                self.spoken.popitem(last=False)
        return {"id": clip, "kind": "policy.changed", "at": change.get("observed_at"), "text": self.spoken[clip],
                "link": f"{self.ctx.settings.dashboard_url}/#/{self.ctx.settings.workspace}/changes/{change['id']}"}

    async def listing(self, limit=20):
        # One query for the list (change briefs), not one detail read per change: browsers poll this.
        changes = await self.ctx.endpoints.get("/api/changes", limit=limit)
        items = [self.change_clip(change) for change in changes if change.get("previous_version") is not None]
        items += list(self.events.values())
        items.sort(key=lambda item: str(item.get("at") or ""), reverse=True)
        return items[:limit]

    async def brief(self):
        overview = await self.ctx.endpoints.get("/api/overview")
        text = brief_sentence(overview)
        clip = "brief-" + hashlib.sha256(text.encode()).hexdigest()[:16]
        self.briefs[clip] = text
        while len(self.briefs) > 50:
            self.briefs.popitem(last=False)
        return {"id": clip, "text": text, "words": len(text.split())}

    async def text_for(self, clip):
        if not CLIP_ID.fullmatch(clip or ""):
            return None
        if clip.startswith("change-"):
            if clip in self.spoken:
                return self.spoken[clip]
            with self.ctx.db_factory() as db:
                change = db.get(Change, int(clip[7:]))
                if change is None or change.previous_id is None:
                    return None
            return self.change_clip(await self.ctx.endpoints.get("/api/changes/{change_id}", change_id=change.id))["text"]
        if clip.startswith("brief-"):
            return self.briefs.get(clip)
        item = self.events.get(clip)
        return item["text"] if item else None

    def status(self):
        return {"configured": self.ctx.settings.voice_ready, "missing": self.ctx.settings.voice_missing(),
                "voice_id": self.ctx.settings.elevenlabs_voice_id, "model": self.ctx.settings.elevenlabs_model,
                "synthesized": self.speech.calls}
