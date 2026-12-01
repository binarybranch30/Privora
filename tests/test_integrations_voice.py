"""I6 · Spoken alerts and the briefing, with ElevenLabs' text-to-speech API mocked."""
import asyncio
import json

import httpx

from integration_harness import CANARIES, anonymous, event, held_change, signed_in, stack  # noqa: F401 - fixture
from privora.integrations.text import BRIEF_WORD_LIMIT, brief_sentence

KEY = "el-test-key-not-real-0123456789"
MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00fake-mp3-frames"


class ElevenLabs:
    def __init__(self, status=200, content=MP3, kind="audio/mpeg", fail=None):
        self.requests, self.status, self.content, self.kind, self.fail = [], status, content, kind, fail

    def __call__(self, request):
        self.requests.append(request)
        if self.fail:
            raise self.fail(request=request)
        return httpx.Response(self.status, content=self.content, headers={"content-type": self.kind})


async def test_policy_change_is_spoken_once_and_cached(stack):
    build, policies, _ = stack
    api = ElevenLabs()
    app = build(elevenlabs_api_key=KEY, elevenlabs_voice_id="VoiceId12345", transport=httpx.MockTransport(api))
    async with app.router.lifespan_context(app), signed_in(app) as http:
        change_id = await held_change(app, policies)
        listing = (await http.get("/api/integrations/voice")).json()
        assert listing["configured"] and listing["missing"] == []
        alert = listing["alerts"][0]
        assert alert["id"] == f"change-{change_id}"
        assert alert["text"] == ("Coder changed its terms. AI training: now may be used for training, was never used for training. "
                                 "1 confidential request is held; public work continues.")

        first = await http.get(f"/api/integrations/voice/audio/{alert['id']}")
        assert first.status_code == 200 and first.content == MP3 and first.headers["content-type"] == "audio/mpeg"
        again = await http.get(f"/api/integrations/voice/audio/{alert['id']}")
        assert again.content == MP3 and len(api.requests) == 1                      # cached: paid once

        sent = api.requests[0]
        assert sent.url.path == "/v1/text-to-speech/VoiceId12345" and sent.url.params["output_format"] == "mp3_44100_128"
        assert sent.headers["xi-api-key"] == KEY
        assert json.loads(sent.content) == {"text": alert["text"], "model_id": "eleven_multilingual_v2"}

        # More work held later: the alert keeps its first sentence, so it is never paid for twice.
        from integration_harness import drain
        app.state.queue.submit("ana", "ana-review", "secret-code", "c4")
        await drain(app.state.queue)
        assert (await http.get("/api/integrations/voice")).json()["alerts"][0]["text"] == alert["text"]
        assert (await http.get(f"/api/integrations/voice/audio/{alert['id']}")).content == MP3 and len(api.requests) == 1

        # Concurrent requests for a new sentence pay once.
        brief = (await http.get("/api/integrations/voice/brief")).json()
        assert brief["words"] <= BRIEF_WORD_LIMIT and "Test Co briefing." in brief["text"] and "2 confidential requests are held." in brief["text"]
        results = await asyncio.gather(*[http.get(f"/api/integrations/voice/audio/{brief['id']}") for _ in range(4)])
        assert all(item.status_code == 200 for item in results) and len(api.requests) == 2

        # Hub events other than policy changes get their own clip; a policy.changed event is not announced twice.
        hub = app.state.integrations
        hub.handle(event("approval.withdrawn", event_id="evt-9", service_id="coder"))
        hub.handle(event("policy.changed", change_id=change_id, event_id="evt-10"))
        hub.handle(event("test", event_id="evt-11", workspace="production"))       # another workspace: ignored
        await hub.settle()
        ids = [item["id"] for item in (await http.get("/api/integrations/voice")).json()["alerts"]]
        assert ids.count(f"change-{change_id}") == 1 and "event-evt-9" in ids and "event-evt-11" not in ids
        withdrawn = next(item for item in (await http.get("/api/integrations/voice")).json()["alerts"] if item["id"] == "event-evt-9")
        assert withdrawn["text"] == "A reviewer withdrew approval of Coder's terms. Confidential work to it waits again."

        for spoken in [item["text"] for item in (await http.get("/api/integrations/voice")).json()["alerts"]] + [brief["text"]]:
            assert not any(canary in spoken for canary in CANARIES)

        assert (await http.get("/api/integrations/voice/audio/change-1")).status_code == 404       # a first reading isn't a change
        for clip in ("change-999", "event-unknown", "brief-0000000000000000", "../../etc/passwd", "change-1;rm"):
            assert (await http.get(f"/api/integrations/voice/audio/{clip}")).status_code == 404
        async with anonymous(app) as stranger:
            assert (await stranger.get(f"/api/integrations/voice/audio/{alert['id']}")).status_code == 401
            assert (await stranger.get("/api/integrations/voice")).status_code == 401


async def test_without_a_key_the_player_explains_what_is_missing(stack):
    build, policies, _ = stack
    api = ElevenLabs()
    app = build(transport=httpx.MockTransport(api))
    async with app.router.lifespan_context(app), signed_in(app) as http:
        change_id = await held_change(app, policies)
        listing = (await http.get("/api/integrations/voice")).json()
        assert not listing["configured"] and listing["missing"] == ["ELEVENLABS_API_KEY"]
        assert listing["alerts"][0]["id"] == f"change-{change_id}"                # still listed, as text
        response = await http.get(f"/api/integrations/voice/audio/change-{change_id}")
        assert response.status_code == 409 and "ELEVENLABS_API_KEY" in response.json()["detail"]
        assert api.requests == []


async def test_elevenlabs_failures_are_explained_without_the_key(stack, tmp_path):
    build, policies, _ = stack
    cases = [(ElevenLabs(status=401), 502, "refused the API key"), (ElevenLabs(status=429), 503, "rate limiting"),
             (ElevenLabs(status=500), 502, "HTTP 500"), (ElevenLabs(kind="application/json", content=b"{}"), 502, "other than audio"),
             (ElevenLabs(fail=lambda request: httpx.ConnectError("down", request=request)), 502, "couldn't be reached"),
             (ElevenLabs(content=b"x" * 3_000_001), 502, "more audio")]
    for number, (api, status, words) in enumerate(cases):
        app = build(elevenlabs_api_key=KEY, voice_cache_dir=str(tmp_path / f"cache-{number}"), transport=httpx.MockTransport(api))
        async with app.router.lifespan_context(app), signed_in(app) as http:
            if number == 0:
                change_id = await held_change(app, policies)
            response = await http.get(f"/api/integrations/voice/audio/change-{change_id}")
            assert response.status_code == status and words in response.json()["detail"], (number, response.text)
            assert KEY not in response.text
            assert not list((tmp_path / f"cache-{number}").glob("*.mp3"))         # nothing cached after a failure


def test_brief_stays_within_twenty_seconds_for_any_overview():
    overview = {"workspace": {"name": "A very long workspace name that goes on and on " * 3},
                "providers": [{"status": "APPROVED"}] * 40 + [{"status": "REVIEW_REQUIRED"}] * 17,
                "counts_24h": {"DELIVERED": 123456, "BLOCKED": 7}, "waiting": 9999,
                "latest_change": {"service": "Service " * 20, "dimensions": [
                    {"dimension": "training", "before": {"status": "RESOLVED", "value": "PROHIBITED"},
                     "after": {"status": "RESOLVED", "value": "PERMITTED"}}]}}
    text = brief_sentence(overview)
    assert len(text.split()) <= BRIEF_WORD_LIMIT and text.endswith(".")
    assert brief_sentence({"workspace": {"name": "Empty"}, "providers": []}) == (
        "Empty briefing. Privora watches 0 services: 0 approved, 0 not approved. In the last day, 0 requests delivered and 0 blocked. "
        "Nothing is held.")
