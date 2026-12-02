"""Fire demo moments on the local Sandbox, so every integration visibly does something on cue.

    uv run python scripts/demo_fire.py notice [provider] [days]   a fictional "we're changing our terms" email
    uv run python scripts/demo_fire.py brief                      the spoken briefing, played on this Mac
    uv run python scripts/demo_fire.py test                       a test event through the event hub (n8n → Slack)

`notice` sends a vendor email for one of the Sandbox's fictional services (default: DocMind, effective in 18 days).
Privora matches the sender, finds the date and adds it to Upcoming changes and the calendar feed. The event hub
sends `notice.received` to n8n and Slack, and Privora speaks the alert (played here with `afplay`).

Sandbox only: it refuses any other workspace. It signs in with the admin secret from `.env.sandbox`, on this machine.
"""
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import date, timedelta
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8002"
NAMES = {"codepilot": "CodePilot", "financeparse": "FinanceParse", "supportflow": "SupportFlow", "docmind": "DocMind",
         "translatex": "TranslateX", "meetingiq": "MeetingIQ", "vectorvault": "VectorVault", "marketforge": "MarketForge",
         "voiceforge": "VoiceForge"}


def session():
    env = dotenv_values(ROOT / ".env.sandbox")
    if env.get("LIVE_WORKSPACE") != "sandbox":
        raise SystemExit("This only runs against the Sandbox workspace")
    http = httpx.Client(base_url=BASE, headers={"X-Privora-Live": "1"}, timeout=90)
    http.post("/api/session", json={"secret": env["LIVE_ADMIN_SECRET"]}).raise_for_status()
    http.headers["Cookie"] = "privora_session=" + http.cookies.get("privora_session", path="/api/ws/sandbox")
    return http


def play(http, clip_id):
    audio = http.get(f"/api/integrations/voice/audio/{clip_id}")
    if audio.status_code != 200:
        print(f"  (no audio: {audio.status_code} {audio.text[:120]})")
        return
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as out:
        out.write(audio.content)
    subprocess.run(["afplay", out.name], check=False)


def notice(provider="docmind", days=18):
    if provider not in NAMES:
        raise SystemExit(f"Unknown provider; choose one of {', '.join(NAMES)}")
    name, when = NAMES[provider], date.today() + timedelta(days=int(days))
    http = session()
    body = (f"Hello,\n\nWe're updating {name}'s privacy policy. The new terms take effect on "
            f"{when.day} {when.strftime('%B %Y')}. From that date, we may use customer content to train and improve "
            f"our models.\n\nThis is a fictional notice for the Privora Sandbox demo.\n\nThe {name} team")
    reply = http.post("/api/notices", json={"sender": f"legal@{provider}.example", "subject": f"{name} is updating its privacy terms",
                                            "body": body, "message_id": f"<demo-{uuid.uuid4()}@{provider}.example>"})
    reply.raise_for_status()
    view = reply.json()
    print(f"Vendor email from {provider}.example: {view['status']}, effective {view.get('effective_date')} "
          f"(in {view.get('days_until')} days)")
    print(f"  {view.get('summary')}")
    print("  Look at: Upcoming changes · Apple Calendar (⌘R) · Slack #all-privora (via n8n) · n8n Executions")
    time.sleep(2.5)
    events = http.get("/api/integrations/voice").json().get("alerts") or []
    clip = next((item for item in events if item.get("kind") == "notice.received"), None)
    if clip:
        print(f"  Speaking: {clip.get('text')}")
        play(http, clip["id"])


def brief():
    http = session()
    text = http.get("/api/integrations/voice/brief").json()
    print("Briefing:", text.get("text"))
    play(http, text.get("id") or "brief")


def test():
    http = session()
    print("Test event to n8n:", http.post("/api/integrations/test", json={"target": "n8n"}).json())


if __name__ == "__main__":
    command, *args = sys.argv[1:] or ["notice"]
    {"notice": notice, "brief": brief, "test": test}.get(command, lambda *_: print(__doc__))(*args)
