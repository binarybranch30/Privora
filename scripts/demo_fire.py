"""Fire demo moments on the local Sandbox, so every integration visibly does something on cue.

    uv run python scripts/demo_fire.py notice [provider] [days]   a fictional "we're changing our terms" email
    uv run python scripts/demo_fire.py brief                      the spoken briefing, played on this Mac
    uv run python scripts/demo_fire.py test                       a test event through the event hub (n8n → Slack)
    uv run python scripts/demo_fire.py break [provider]           add "we may train on your data" to its terms
    uv run python scripts/demo_fire.py fix [provider]             restore its original terms

`break codepilot` is the fallback demo: CodePilot's terms stop meeting the rule, so Riya's code review moves to
ReviewLoop (Fallbacks on the dashboard). `fix codepilot` puts the original terms back and work returns to CodePilot.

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

import html
import re

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8002"
SITE = "https://127.0.0.1:8450"
TRAINING = "We may use customer content to train and improve our models."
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


def site_editor(provider):
    """Sign in to the local Policy Sandbox site as a demo editor; returns (client, current terms, base revision)."""
    passcode = dotenv_values(ROOT / "secrets" / "policy-site.env")["POLICY_SITE_PASSCODE"]
    site = httpx.Client(base_url=SITE, verify=str(ROOT / "certs" / "policy-site.crt"), timeout=30)
    signed = site.post("/login", data={"passcode": passcode, "label": "Demo cue", "next": f"/edit/{provider}"})
    if signed.status_code not in (200, 303):        # 303: signed in, sent on to the editor
        signed.raise_for_status()
    page = site.get(f"/edit/{provider}").text
    content = html.unescape(re.search(r'<textarea name="content"[^>]*>(.*?)</textarea>', page, re.S).group(1))
    base = re.search(r'name="base" value="(\d+)"', page)
    return site, content, base.group(1) if base else ""


def break_terms(provider="codepilot"):
    site, content, base = site_editor(provider)
    if TRAINING in content:
        print(f"{NAMES.get(provider, provider)}'s terms already allow training.")
        return
    reply = site.post(f"/edit/{provider}/publish", data={"content": content.rstrip() + "\n\n" + TRAINING + "\n",
                                                          "note": "Demo: training allowed", "base": base})
    print(f"{NAMES.get(provider, provider)} now says: \"{TRAINING}\" ({reply.status_code})")
    print("  Within ~5 s: confidential work is held, or moves to its backup. Look at: Fallbacks · Overview · Slack")


def fix_terms(provider="codepilot"):
    site, _, base = site_editor(provider)
    reply = site.post(f"/edit/{provider}/revert", data={"base": base})
    print(f"{NAMES.get(provider, provider)}'s original terms are back ({reply.status_code}). Work returns to it within ~5 s.")


def test():
    http = session()
    print("Test event to n8n:", http.post("/api/integrations/test", json={"target": "n8n"}).json())


if __name__ == "__main__":
    command, *args = sys.argv[1:] or ["notice"]
    {"notice": notice, "brief": brief, "test": test, "break": break_terms, "fix": fix_terms}.get(
        command, lambda *_: print(__doc__))(*args)
