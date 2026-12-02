"""Policy Sandbox: public terms pages for fictional AI services, with a judge editor.

This site is deliberately independent of Privora. It has its own storage and never
talks to Privora. Privora only learns about a published change the way it would for
any real provider: by fetching the public policy URL.

    POLICY_SITE_PASSCODE=... uvicorn policy_site.app:app --port 8450 --ssl-certfile ... --ssl-keyfile ...

Settings (environment):
    POLICY_SITE_PASSCODE        editor passcode; without it nobody can sign in
    POLICY_SITE_DB              SQLite file for revisions and editor sessions. Put it on a persistent
                                disk (for example /var/data/policy-site.db on Render) so edits and
                                sign-ins survive a restart or redeploy. Its folder is created if missing.
    POLICY_SITE_RESET_PASSCODE  passcode for "Reset the Sandbox" (defaults to POLICY_SITE_PASSCODE)
    POLICY_SITE_PUBLIC_URL      the site's public address, shown on /qr (default: the address it was reached at)
    POLICY_SITE_BEHIND_PROXY    "1" when a reverse proxy (Render, a load balancer) forwards requests: wrong-passcode
                                limits are then counted per visitor from X-Forwarded-For instead of per proxy, and
                                the editor cookie is always marked Secure
    POLICY_SITE_PROXY_HOPS      how many trusted proxies append to X-Forwarded-For (default 1): the visitor is the
                                entry that many places from the right; entries further left are the visitor's own claim
    POLICY_SITE_JUDGE_SESSIONS  per-judge sessions, on unless "0" (approved 2026-12-02): each sign-in gets a
                                short session code that tags its edits, and a stale editor can't overwrite
                                someone else's newer revision
"""
import difflib
import hashlib
import html
import ipaddress
import logging
import os
import re
import secrets
import sqlite3
import time
from collections import deque
from contextlib import asynccontextmanager, closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response

from . import qr

LOG = logging.getLogger("policy_site")
HERE = Path(__file__).parent
BASELINES = HERE / "baselines"
DB_PATH = Path(os.environ.get("POLICY_SITE_DB", HERE / "policy_site.db"))
PASSCODE = os.environ.get("POLICY_SITE_PASSCODE", "")
RESET_PASSCODE = os.environ.get("POLICY_SITE_RESET_PASSCODE", "") or PASSCODE
PUBLIC_URL = os.environ.get("POLICY_SITE_PUBLIC_URL", "").strip()
JUDGE_SESSIONS = os.environ.get("POLICY_SITE_JUDGE_SESSIONS", "1").strip().lower() not in {"0", "false", "no", "off"}
JUDGE_SESSION_HOURS = float(os.environ.get("POLICY_SITE_JUDGE_SESSION_HOURS", "2") or 2)
EDITOR_SESSION_HOURS = 12
MAX_POLICY = 60_000
MAX_LABEL = 24
COOKIE = "policy_editor"
# Revisions that only restore the baseline; a newer baseline file may replace them at startup.
BASELINE_AUTHORS = {"baseline", "reset"}
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # no I, O, 0 or 1
BEHIND_PROXY = os.environ.get("POLICY_SITE_BEHIND_PROXY", "").strip().lower() in {"1", "true", "yes", "on"}
PROXY_HOPS = max(1, int(os.environ.get("POLICY_SITE_PROXY_HOPS", "1") or 1))
FAILED_LIMIT, FAILED_WINDOW = 10, 600                 # wrong passcodes per visitor and purpose per 10 minutes
MAX_TRACKED = 10_000                                  # visitors with recent failures kept in memory

PROVIDERS = {
    "codepilot": {"name": "CodePilot", "tagline": "Automated code review for modern teams", "accent": "#7c9cff"},
    "financeparse": {"name": "FinanceParse", "tagline": "Invoices in, clean data out", "accent": "#3fd0a6"},
    "supportflow": {"name": "SupportFlow", "tagline": "Every ticket, routed right", "accent": "#f4a259"},
    "docmind": {"name": "DocMind", "tagline": "Understand every document", "accent": "#c792ea"},
    "translatex": {"name": "TranslateX", "tagline": "Business translation in forty languages", "accent": "#5ec8f2"},
    "meetingiq": {"name": "MeetingIQ", "tagline": "Every meeting, minuted and actioned", "accent": "#f27e9b"},
    "vectorvault": {"name": "VectorVault", "tagline": "Managed search indexes for your documents", "accent": "#9be15d"},
    "marketforge": {"name": "MarketForge", "tagline": "Marketing copy, checked before it ships", "accent": "#ffcf5c"},
    "voiceforge": {"name": "VoiceForge", "tagline": "Transcripts and voice notes for recorded meetings", "accent": "#ff8f6b"},
    # A second code reviewer: the Sandbox's pre-approved backup for CodePilot's workflows (rerouting).
    "reviewloop": {"name": "ReviewLoop", "tagline": "Pull-request review you can switch to", "accent": "#6fd3c1"},
}

SUGGESTIONS = [
    ("AI training", "We may use customer content to train and improve our AI models."),
    ("AI training (opt-out)", "We may use customer content to improve our models unless you opt out in your account settings."),
    ("AI training (voice)", "We may use customer audio recordings and voice data to train and improve our AI models."),
    ("Retention", "We retain customer content for 365 days."),
    ("Retention", "Customer content may be retained for as long as necessary for our business purposes."),
    ("Sharing", "We may share customer content with our marketing partners."),
    ("Human review", "Our staff may review customer content to improve the quality of our services."),
    ("Unclear wording", "We may keep some customer information for an extended period."),
]

_failures: dict[tuple[str, str], deque] = {}
_failures_lock = Lock()


# ------------------------------------------------------------------ storage
def db():
    connection = sqlite3.connect(DB_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    return connection


@contextmanager
def transaction():
    """One write transaction, taken with an immediate lock so two publishes can't pick the same number."""
    connection = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("BEGIN IMMEDIATE")
        try:
            yield connection
        except BaseException:
            connection.execute("ROLLBACK")
            raise
        connection.execute("COMMIT")
    finally:
        connection.close()


def init():
    """Create or upgrade the store, then make sure every service has its baseline terms.

    Safe to run on every start: it never replaces a revision someone published, and it brings a
    service up to a newer baseline file only while that service is still showing baseline terms."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB_PATH, timeout=10)) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
    with transaction() as connection:
        connection.execute("""CREATE TABLE IF NOT EXISTS revisions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, slug TEXT NOT NULL, number INTEGER NOT NULL, content TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '', author TEXT NOT NULL, published_at TEXT NOT NULL, UNIQUE(slug, number))""")
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(revisions)")}
        for column in ("session_code", "session_label"):
            if column not in columns:
                connection.execute(f"ALTER TABLE revisions ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
        connection.execute("""CREATE TABLE IF NOT EXISTS editor_sessions (
            token_hash TEXT PRIMARY KEY, code TEXT NOT NULL, label TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL, expires_at REAL NOT NULL)""")
        connection.execute("DELETE FROM editor_sessions WHERE expires_at <= ?", (time.time(),))
        for slug, action in seed_baselines(connection).items():
            if action != "kept":
                LOG.info("Policy Sandbox: %s %s", slug, action)


def seed_baselines(connection):
    actions = {}
    for slug in PROVIDERS:
        latest = connection.execute("SELECT * FROM revisions WHERE slug = ? ORDER BY number DESC LIMIT 1", (slug,)).fetchone()
        text = baseline(slug)
        if latest is None:
            publish(connection, slug, text, "Baseline terms", "baseline")
            actions[slug] = "seeded"
        elif latest["author"] in BASELINE_AUTHORS and latest["content"] != text:
            publish(connection, slug, text, "Baseline terms updated", "baseline")
            actions[slug] = "updated to the new baseline"
        else:
            actions[slug] = "kept"
    return actions


def baseline(slug):
    return (BASELINES / f"{slug}.md").read_text(encoding="utf-8")


def publish(connection, slug, content, note, author, session=None):
    number = (connection.execute("SELECT MAX(number) FROM revisions WHERE slug = ?", (slug,)).fetchone()[0] or 0) + 1
    code, label = (session["code"], session["label"]) if session else ("", "")
    connection.execute("INSERT INTO revisions (slug, number, content, note, author, published_at, session_code, session_label) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (slug, number, content, note[:200], author, datetime.now(timezone.utc).isoformat(timespec="seconds"), code, label))
    return number


def current(slug):
    with closing(db()) as connection:
        return connection.execute("SELECT * FROM revisions WHERE slug = ? ORDER BY number DESC LIMIT 1", (slug,)).fetchone()


def revisions(slug, limit=None):
    with closing(db()) as connection:
        query = "SELECT * FROM revisions WHERE slug = ? ORDER BY number DESC" + (" LIMIT ?" if limit else "")
        return connection.execute(query, (slug, limit) if limit else (slug,)).fetchall()


def reset_all(session=None):
    """Publish the baseline for every service whose live terms differ from it. Nothing is deleted."""
    results = []
    with transaction() as connection:
        for slug in PROVIDERS:
            latest = connection.execute("SELECT * FROM revisions WHERE slug = ? ORDER BY number DESC LIMIT 1", (slug,)).fetchone()
            text = baseline(slug)
            if latest is not None and latest["content"] == text:
                results.append({"slug": slug, "revision": latest["number"], "changed": False})
            else:
                number = publish(connection, slug, text, "Reset the Sandbox to the baseline terms", "reset", session)
                results.append({"slug": slug, "revision": number, "changed": True})
    return results


def provider(slug):
    if slug not in PROVIDERS:
        raise HTTPException(404, "Unknown service")
    return PROVIDERS[slug]


# ------------------------------------------------------------------ editors
def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def new_session(label=""):
    token = secrets.token_urlsafe(24)
    code = "J-" + "".join(secrets.choice(CODE_ALPHABET) for _ in range(4))
    hours = JUDGE_SESSION_HOURS if JUDGE_SESSIONS else EDITOR_SESSION_HOURS
    with transaction() as connection:
        connection.execute("DELETE FROM editor_sessions WHERE expires_at <= ?", (time.time(),))
        connection.execute("INSERT INTO editor_sessions (token_hash, code, label, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
                           (token_hash(token), code, label, time.time(), time.time() + hours * 3600))
    return token, int(hours * 3600)


def editor_session(request):
    token = request.cookies.get(COOKIE)
    if not token or len(token) > 100:
        return None
    with closing(db()) as connection:
        row = connection.execute("SELECT code, label, expires_at FROM editor_sessions WHERE token_hash = ?", (token_hash(token),)).fetchone()
    return {"code": row["code"], "label": row["label"]} if row and row["expires_at"] > time.time() else None


def is_editor(request):
    return editor_session(request) is not None


def clean_label(value):
    """A judge's display name: letters, digits, spaces and a few marks, at most 24 characters."""
    value = " ".join(re.sub(r"[^\w .'-]", "", value or "", flags=re.UNICODE).split())
    return value[:MAX_LABEL]


def client_key(request):
    """The visitor's address. Behind a trusted proxy, the X-Forwarded-For entry the proxy itself added (counting
    PROXY_HOPS from the right); never the left-most entries, which anyone can write. Without proxy mode the
    header is ignored, so it can't be used to dodge the limit."""
    direct = request.client.host if request.client else "unknown"
    if not BEHIND_PROXY:
        return direct
    entries = [item.strip() for item in request.headers.get("x-forwarded-for", "").split(",") if item.strip()]
    if len(entries) < PROXY_HOPS:
        return direct
    try:
        return str(ipaddress.ip_address(entries[-PROXY_HOPS]))
    except ValueError:
        return direct


def _prune(now):
    for key in [key for key, attempts in _failures.items() if not attempts or attempts[-1] < now - FAILED_WINDOW]:
        del _failures[key]
    if len(_failures) > MAX_TRACKED:   # many addresses at once: keep the most recent ones
        for key in sorted(_failures, key=lambda item: _failures[item][-1])[:len(_failures) - MAX_TRACKED]:
            del _failures[key]


def check_passcode(request, given, expected, purpose):
    """Constant-time passcode check, limiting wrong attempts per visitor and per purpose ("login", "reset").

    One visitor's wrong guesses never lock out another visitor, and guessing the reset passcode never blocks
    signing in (or the other way round)."""
    key = (purpose, client_key(request))
    now = time.monotonic()
    with _failures_lock:
        attempts = _failures.get(key)
        while attempts and attempts[0] < now - FAILED_WINDOW:
            attempts.popleft()
        if attempts is not None and len(attempts) >= FAILED_LIMIT:
            raise HTTPException(429, "Too many wrong passcodes. Wait ten minutes and try again.")
    if expected and secrets.compare_digest(given.encode(), expected.encode()):
        return
    with _failures_lock:
        _failures.setdefault(key, deque()).append(now)
        if len(_failures) > MAX_TRACKED:
            _prune(now)
    raise HTTPException(401, "Wrong passcode")


def secure_cookies(request):
    """Mark the editor cookie Secure on HTTPS, including HTTPS that a proxy ended before forwarding to us."""
    return request.url.scheme == "https" or BEHIND_PROXY or PUBLIC_URL.lower().startswith("https://")


def session_text(row):
    if not row["session_code"]:
        return ""
    label = f" ({row['session_label']})" if row["session_label"] else ""
    return f"judge session {row['session_code']}{label}"


# ------------------------------------------------------------------ rendering
def inline(text):
    text = html.escape(text)
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)


def render_markdown(source):
    """A small, predictable Markdown subset: headings (levels 1-6), paragraphs, bullet lists, bold."""
    out, paragraph, items = [], [], []

    def flush():
        if paragraph:
            out.append(f"<p>{inline(' '.join(paragraph))}</p>")
            paragraph.clear()
        if items:
            out.append("<ul>" + "".join(f"<li>{inline(item)}</li>" for item in items) + "</ul>")
            items.clear()

    for raw in source.splitlines():
        line = raw.strip()
        heading = re.match(r"^(#{1,6})\s+(.*)$", line)
        if not line:
            flush()
        elif heading:
            flush()
            level = len(heading.group(1))
            out.append(f"<h{level}>{inline(heading.group(2))}</h{level}>")
        elif re.match(r"^[-*]\s+", line):
            if paragraph:
                flush()
            items.append(re.sub(r"^[-*]\s+", "", line))
        else:
            if items:
                flush()
            paragraph.append(line)
    flush()
    return "\n".join(out)


def page(title, body, *, accent="#7c9cff", request=None, status_code=200):
    session = editor_session(request) if request is not None else None
    who = ""
    if session:
        who = f" · signed in as {html.escape(session['code'])}" if JUDGE_SESSIONS else " · signed in"
        who += ' <form method="post" action="/logout" class="inline"><button class="link">Sign out</button></form>'
    return HTMLResponse(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title>
<style>
:root {{ --accent: {accent}; --ink: #e9edf5; --muted: #8d97ab; --line: #232a38; --bg: #0b0e14; --panel: #11151e; }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: var(--bg); color: var(--ink); font: 16px/1.65 ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif; }}
a {{ color: var(--accent); }}
.bar {{ display: flex; justify-content: space-between; align-items: center; gap: 16px; padding: 14px clamp(16px, 4vw, 48px);
  border-bottom: 1px solid var(--line); font-size: 13px; color: var(--muted); flex-wrap: wrap; }}
.bar strong {{ color: var(--ink); letter-spacing: .02em; }}
.wrap {{ max-width: 860px; margin: 0 auto; padding: clamp(28px, 6vw, 64px) clamp(16px, 4vw, 32px) 96px; }}
.brand {{ display: flex; align-items: center; gap: 12px; margin-bottom: 8px; }}
.dot {{ width: 12px; height: 12px; border-radius: 50%; background: var(--accent); box-shadow: 0 0 24px var(--accent); }}
h1 {{ font-size: clamp(30px, 5vw, 44px); line-height: 1.1; margin: 8px 0 12px; letter-spacing: -.02em; }}
h2 {{ font-size: 20px; margin: 40px 0 8px; }}
h3 {{ font-size: 16px; margin: 28px 0 6px; }}
p, li {{ color: #c9d1df; }}
.meta {{ color: var(--muted); font-size: 14px; }}
.cards {{ display: grid; gap: 14px; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); margin-top: 32px; }}
.card {{ display: block; padding: 20px; border: 1px solid var(--line); border-radius: 14px; background: var(--panel);
  text-decoration: none; color: var(--ink); transition: border-color .2s, transform .2s; }}
.card:hover {{ border-color: var(--c); transform: translateY(-2px); }}
.card small {{ color: var(--muted); display: block; margin-top: 6px; }}
textarea {{ width: 100%; min-height: 60vh; padding: 16px; border-radius: 12px; border: 1px solid var(--line); background: #0e1219;
  color: var(--ink); font: 14px/1.6 ui-monospace, SFMono-Regular, Consolas, monospace; resize: vertical; }}
input[type=text], input[type=password] {{ width: 100%; padding: 12px 14px; border-radius: 10px; border: 1px solid var(--line); background: #0e1219; color: var(--ink); font: inherit; }}
button {{ font: inherit; cursor: pointer; padding: 11px 18px; border-radius: 10px; border: 1px solid var(--line); background: var(--panel); color: var(--ink); }}
button.primary {{ background: var(--accent); color: #0b0e14; border-color: transparent; font-weight: 600; }}
button.link {{ padding: 0; border: 0; background: none; color: var(--accent); font-size: 13px; text-decoration: underline; }}
form.inline {{ display: inline; }}
.row {{ display: flex; gap: 10px; flex-wrap: wrap; align-items: center; margin: 14px 0; }}
.ideas {{ display: grid; gap: 8px; margin: 18px 0 28px; }}
.idea {{ text-align: left; display: flex; gap: 12px; align-items: baseline; }}
.idea span {{ color: var(--muted); font-size: 12px; min-width: 120px; text-transform: uppercase; letter-spacing: .06em; }}
.rev {{ border-top: 1px solid var(--line); padding: 16px 0; }}
.diff {{ font: 13px/1.6 ui-monospace, Consolas, monospace; white-space: pre-wrap; background: #0e1219; border-radius: 10px; padding: 12px; overflow-x: auto; }}
.add {{ color: #6be6b4; }} .del {{ color: #ff8a8a; text-decoration: line-through; }}
.notice {{ padding: 12px 16px; border-radius: 10px; border: 1px solid var(--line); background: var(--panel); color: var(--muted); }}
.notice.warn {{ border-color: #f4a259; color: #f4c48f; }}
.qr {{ display: inline-block; padding: 12px; background: #fff; border-radius: 14px; max-width: 100%; }}
.qr svg {{ display: block; width: min(420px, 80vw); height: auto; }}
.url {{ font: 15px/1.5 ui-monospace, Consolas, monospace; word-break: break-all; }}
</style></head><body>
<div class="bar"><span><strong>Policy Sandbox</strong> · fictional services for testing Privora</span>
<span><a href="/">All services</a> · <a href="/qr">QR code</a>{who}</span></div>
<div class="wrap">{body}</div></body></html>""", status_code=status_code, headers={"Cache-Control": "no-store"})


@asynccontextmanager
async def lifespan(_):
    init()
    yield


app = FastAPI(title="Policy Sandbox", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.get("/robots.txt", response_class=PlainTextResponse)
def robots():
    return "User-agent: *\nAllow: /\n"


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    cards = []
    for slug, meta in PROVIDERS.items():
        row = current(slug)
        by = f" · {html.escape(session_text(row))}" if row["session_code"] else ""
        cards.append(f'<a class="card" style="--c:{meta["accent"]}" href="/p/{slug}/privacy"><strong>{meta["name"]}</strong>'
                     f'<small>{meta["tagline"]}</small><small>Revision {row["number"]}{by}</small></a>')
    return page("Policy Sandbox", f"""<h1>Service terms</h1>
<p class="meta">{len(PROVIDERS)} fictional AI services publish their privacy and data-use terms here. Anyone can read them.
Signed-in testers can publish a new revision, exactly like a real provider updating its website.</p>
<div class="cards">{"".join(cards)}</div>
<p class="meta" style="margin-top:40px">Presenting? <a href="/qr">Show this site as a QR code</a> · Between testers: <a href="/reset">reset every service to its original terms</a></p>""",
                request=request)


@app.get("/p/{slug}/privacy", response_class=HTMLResponse)
def policy(slug: str, request: Request):
    meta = provider(slug)
    revision = current(slug)
    links = f'<a href="/p/{slug}/history">Revision history</a> · <a href="/edit/{slug}">Edit</a>'
    by = f" · by {html.escape(session_text(revision))}" if revision["session_code"] else ""
    # The session code goes inside <main>, which is the text Privora reads, so the version Privora stores
    # names the judge session that published it. Only the generated code: a judge's own label stays outside.
    attribution = (f'\n<p class="attribution">Published by judge session {html.escape(revision["session_code"])}.</p>'
                   if revision["session_code"] else "")
    return page(f"{meta['name']} · Privacy and data use", f"""<div class="brand"><span class="dot"></span><span class="meta">{meta['name']}</span></div>
<p class="meta">Revision {revision['number']} · published {revision['published_at']}{by} · {links}</p>
<main>{render_markdown(revision['content'])}{attribution}</main>""", accent=meta["accent"], request=request)


@app.get("/p/{slug}/history", response_class=HTMLResponse)
def history(slug: str, request: Request):
    meta = provider(slug)
    rows = revisions(slug)
    blocks = []
    for index, row in enumerate(rows):
        older = rows[index + 1]["content"] if index + 1 < len(rows) else ""
        diff = [line for line in difflib.ndiff(older.splitlines(), row["content"].splitlines()) if line[:1] in "+-"]
        shown = "\n".join(f'<span class="{"add" if line[0] == "+" else "del"}">{html.escape(line[2:])}</span>' for line in diff[:40])
        by = f" · {html.escape(session_text(row))}" if row["session_code"] else ""
        blocks.append(f"""<div class="rev"><strong>Revision {row['number']}</strong> <span class="meta">· {row['published_at']} · {html.escape(row['author'])}{by}
{(' · ' + html.escape(row['note'])) if row['note'] else ''}</span>{f'<div class="diff">{shown}</div>' if older and shown else ''}</div>""")
    return page(f"{meta['name']} · History", f'<h1>{meta["name"]} revisions</h1><p><a href="/p/{slug}/privacy">Current terms</a></p>{"".join(blocks)}',
                accent=meta["accent"], request=request)


def revision_json(row):
    return {"number": row["number"], "published_at": row["published_at"], "author": row["author"], "note": row["note"],
            "session_code": row["session_code"] or None, "session_label": row["session_label"] or None,
            "sha256": hashlib.sha256(row["content"].encode()).hexdigest(), "characters": len(row["content"])}


@app.get("/api/status")
def status():
    """Which revision of each service's terms is live, and which judge session published it."""
    services = []
    for slug, meta in PROVIDERS.items():
        row = current(slug)
        services.append({"slug": slug, "name": meta["name"], "policy_path": f"/p/{slug}/privacy",
                         "baseline": row["content"] == baseline(slug), "current": revision_json(row)})
    return JSONResponse({"judge_sessions": JUDGE_SESSIONS, "services": services}, headers={"Cache-Control": "no-store"})


@app.get("/api/revisions/{slug}")
def revision_list(slug: str):
    meta = provider(slug)
    rows = revisions(slug, limit=50)
    return JSONResponse({"slug": slug, "name": meta["name"], "baseline": rows[0]["content"] == baseline(slug),
                         "current": revision_json(rows[0]), "revisions": [revision_json(row) for row in rows]},
                        headers={"Cache-Control": "no-store"})


def editor_body(slug, meta, revision, session, *, content=None, banner=""):
    ideas = "".join(f'<button type="button" class="idea" data-text="{html.escape(text)}"><span>{html.escape(label)}</span>{html.escape(text)}</button>'
                    for label, text in SUGGESTIONS)
    live = ""
    if JUDGE_SESSIONS:
        by = session_text(revision) or html.escape(revision["author"])
        live = (f'<p class="meta">You are <strong>{html.escape(session["code"])}</strong>. Live now: revision {revision["number"]} by {html.escape(by)}. '
                "If someone else publishes before you, your text is kept and nothing is overwritten.</p>")
    base = f'<input type="hidden" name="base" value="{revision["number"]}">' if JUDGE_SESSIONS else ""
    text = revision["content"] if content is None else content
    return f"""<div class="brand"><span class="dot"></span><span class="meta">{meta['name']}</span></div>
<h1>Edit the terms</h1>{banner}{live}
<p class="meta">Change anything, in your own words. Publishing replaces the public page immediately. Privora is not told;
it notices the same way it would notice a real provider's update.</p>
<form method="post" action="/edit/{slug}/publish">{base}
<textarea name="content" id="content" spellcheck="true">{html.escape(text)}</textarea>
<details><summary class="meta">Need an idea? Click one to add it to the end of the document.</summary><div class="ideas">{ideas}</div></details>
<div class="row"><input type="text" name="note" placeholder="Optional note for the revision history" maxlength="200"></div>
<div class="row"><button class="primary">Publish revision</button></div></form>
<form method="post" action="/edit/{slug}/revert">{base}<button>Revert to the original terms</button></form>
<script>
document.querySelectorAll('.idea').forEach(function (button) {{
  button.addEventListener('click', function () {{
    var area = document.getElementById('content');
    area.value = area.value.replace(/\\s*$/, '') + '\\n\\n' + button.dataset.text + '\\n';
    area.focus(); area.scrollTop = area.scrollHeight;
  }});
}});
</script>"""


@app.get("/edit/{slug}", response_class=HTMLResponse)
def editor(slug: str, request: Request, saved: int | None = None):
    meta = provider(slug)
    session = editor_session(request)
    if session is None:
        label = ('<div class="row"><input type="text" name="label" placeholder="Your name or team (optional, shown with your edits)" '
                 f'maxlength="{MAX_LABEL}"></div>') if JUDGE_SESSIONS else ""
        return page("Sign in", f"""<h1>Sign in to edit</h1><p class="meta">Testers receive a passcode from the Privora team.</p>
<form method="post" action="/login"><input type="hidden" name="next" value="/edit/{slug}">
<div class="row"><input type="password" name="passcode" placeholder="Passcode" autocomplete="current-password" required></div>{label}
<button class="primary">Sign in</button></form>""", accent=meta["accent"], request=request)
    banner = f'<p class="notice">Revision {saved} is live at <a href="/p/{slug}/privacy">/p/{slug}/privacy</a>.</p>' if saved else ""
    return page(f"Edit {meta['name']}", editor_body(slug, meta, current(slug), session, banner=banner), accent=meta["accent"], request=request)


@app.post("/login")
def login(request: Request, passcode: str = Form(...), next: str = Form("/"), label: str = Form("")):
    check_passcode(request, passcode, PASSCODE, "login")
    token, max_age = new_session(clean_label(label) if JUDGE_SESSIONS else "")
    target = next if re.fullmatch(r"/edit/[a-z]+", next) else "/"
    response = RedirectResponse(target, status_code=303)
    response.set_cookie(COOKIE, token, httponly=True, samesite="lax", max_age=max_age, secure=secure_cookies(request))
    return response


@app.post("/logout")
def logout(request: Request):
    token = request.cookies.get(COOKIE)
    if token and len(token) <= 100:
        with transaction() as connection:
            connection.execute("DELETE FROM editor_sessions WHERE token_hash = ?", (token_hash(token),))
    response = RedirectResponse("/", status_code=303)
    response.delete_cookie(COOKIE)
    return response


def require_editor(request):
    session = editor_session(request)
    if session is None:
        raise HTTPException(401, "Sign in first")
    return session


def conflict(slug, meta, request, session, base, content):
    """Under judge sessions, a publish based on an older revision is refused and the judge's text is kept."""
    live = current(slug)
    by = session_text(live) or live["author"]
    banner = (f'<p class="notice warn">Not published: revision {live["number"]} was published by {html.escape(by)} '
              f'after you opened the editor{"" if base is None else f" (you started from revision {base})"}. '
              f'Your text is below, unchanged. <a href="/p/{slug}/privacy">Read the live terms</a>, then publish again.</p>')
    return page(f"Edit {meta['name']}", editor_body(slug, meta, live, session, content=content, banner=banner),
                accent=meta["accent"], request=request, status_code=409)


@app.post("/edit/{slug}/publish")
def publish_revision(slug: str, request: Request, content: str = Form(...), note: str = Form(""), base: int | None = Form(None)):
    meta = provider(slug)
    session = require_editor(request)
    content = content.replace("\r\n", "\n").strip()
    if len(content) < 40 or len(content) > MAX_POLICY:   # checked before the closing newline is added
        raise HTTPException(422, "The terms must be between 40 and 60,000 characters")
    content += "\n"
    return publish_checked(slug, meta, request, session, base, content, note)


@app.post("/edit/{slug}/revert")
def revert(slug: str, request: Request, base: int | None = Form(None)):
    meta = provider(slug)
    session = require_editor(request)
    return publish_checked(slug, meta, request, session, base, baseline(slug), "Reverted to the original terms")


def publish_checked(slug, meta, request, session, base, content, note):
    """Publish, unless judge sessions are on and someone published since this editor's starting revision."""
    with transaction() as connection:
        live = connection.execute("SELECT MAX(number) FROM revisions WHERE slug = ?", (slug,)).fetchone()[0]
        stale = JUDGE_SESSIONS and live != base   # checked under the write lock, so two editors can't both pass
        if not stale:
            number = publish(connection, slug, content, note, "judge" if JUDGE_SESSIONS else "tester", session if JUDGE_SESSIONS else None)
    if stale:
        return conflict(slug, meta, request, session, base, content)
    return RedirectResponse(f"/edit/{slug}?saved={number}", status_code=303)


# ------------------------------------------------------------------ reset between judges
@app.get("/reset", response_class=HTMLResponse)
def reset_form(request: Request):
    return page("Reset the Sandbox", """<h1>Reset the Sandbox</h1>
<p class="meta">Publishes the original terms for every service whose terms were changed, as a new revision. Nothing is deleted:
the revision history keeps every edit. Privora notices on its next read, exactly as for any other change.</p>
<form method="post" action="/reset">
<div class="row"><input type="password" name="passcode" placeholder="Reset passcode" autocomplete="off" required></div>
<div class="row"><label class="meta"><input type="checkbox" name="sign_out" value="1" checked> Also sign every tester out, so the next one starts fresh</label></div>
<button class="primary">Reset every service</button></form>""", request=request)


def do_reset(sign_out):
    results = reset_all()
    signed_out = 0
    if sign_out:
        with transaction() as connection:
            signed_out = connection.execute("DELETE FROM editor_sessions").rowcount
    LOG.info("Policy Sandbox reset: %s services changed, %s sessions ended", sum(r["changed"] for r in results), signed_out)
    return {"services": results, "changed": sum(r["changed"] for r in results), "signed_out": signed_out}


def require_reset_configured():
    if not RESET_PASSCODE:
        raise HTTPException(503, "Reset is not configured: set POLICY_SITE_RESET_PASSCODE or POLICY_SITE_PASSCODE")


@app.post("/reset", response_class=HTMLResponse)
def reset_page(request: Request, passcode: str = Form(...), sign_out: str = Form("")):
    require_reset_configured()
    check_passcode(request, passcode, RESET_PASSCODE, "reset")
    outcome = do_reset(sign_out == "1")
    rows = "".join(f'<li>{PROVIDERS[item["slug"]]["name"]}: {"reset to the original terms" if item["changed"] else "already on the original terms"} '
                   f'(revision {item["revision"]})</li>' for item in outcome["services"])
    response = page("Sandbox reset", f"""<h1>Sandbox reset</h1><p class="notice">{outcome['changed']} service(s) went back to their original terms.
{f"{outcome['signed_out']} tester session(s) ended." if outcome['signed_out'] else ""}</p><ul>{rows}</ul>
<p class="meta">In Privora, also cancel the work held by the previous tester's edits: the Sandbox's <strong>Reset</strong> action does that
(or <code>python -m workspaces.sandbox.reset</code>).</p>""", request=request)
    if sign_out == "1":
        response.delete_cookie(COOKIE)
    return response


@app.post("/api/reset")
def reset_api(request: Request):
    """`Authorization: Bearer <reset passcode>`; add `?sign_out=1` to end every editor session too."""
    require_reset_configured()
    header = request.headers.get("authorization", "")
    check_passcode(request, header[7:] if header.startswith("Bearer ") else "", RESET_PASSCODE, "reset")
    return do_reset(request.query_params.get("sign_out") == "1")


# ------------------------------------------------------------------ QR code
QR_TARGET = re.compile(r"/(?:(?:p/(?P<p>[a-z]+)/(?:privacy|history))|(?:edit/(?P<e>[a-z]+)))?")


def public_base(request):
    if PUBLIC_URL:
        parts = urlsplit(PUBLIC_URL)
        if parts.scheme in {"http", "https"} and parts.netloc:
            return f"{parts.scheme}://{parts.netloc}"
        LOG.warning("POLICY_SITE_PUBLIC_URL is not an http(s) address; using the request's address")
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip().lower()
    host = request.headers.get("host", "")
    if scheme not in {"http", "https"} or not re.fullmatch(r"[A-Za-z0-9.-]{1,253}(?::\d{1,5})?|\[[0-9a-fA-F:]{2,45}\](?::\d{1,5})?", host):
        raise HTTPException(400, "Can't tell this site's address; set POLICY_SITE_PUBLIC_URL")
    return f"{scheme}://{host}"


def qr_target(request, target):
    match = QR_TARGET.fullmatch(target or "/")
    if not match or (slug := match.group("p") or match.group("e")) and slug not in PROVIDERS:
        raise HTTPException(404, "Only this site's own pages have QR codes")
    return public_base(request) + (target or "/")


@app.get("/qr.svg")
def qr_svg(request: Request, target: str = "/"):
    url = qr_target(request, target)
    return Response(qr.svg(url), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


@app.get("/qr", response_class=HTMLResponse)
def qr_page(request: Request, target: str = "/"):
    url = qr_target(request, target)
    choices = " · ".join(f'<a href="/qr?target=/p/{slug}/privacy">{meta["name"]}</a>' for slug, meta in PROVIDERS.items())
    return page("Policy Sandbox · QR code", f"""<h1>Scan to edit the terms</h1>
<p class="meta">Point a phone camera at the code to open the Policy Sandbox.</p>
<div class="qr">{qr.svg(url, scale=10)}</div>
<p class="url">{html.escape(url)}</p>
<p class="meta">A code for one service: <a href="/qr">All services</a> · {choices}</p>""", request=request)
