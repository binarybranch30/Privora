"""Policy Sandbox: public terms pages for fictional AI services, with a judge editor.

This site is deliberately independent of Privora. It has its own storage and never
talks to Privora. Privora only learns about a published change the way it would for
any real provider: by fetching the public policy URL.

    POLICY_SITE_PASSCODE=... uvicorn policy_site.app:app --port 8450 --ssl-certfile ... --ssl-keyfile ...
"""
import difflib
import html
import os
import re
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager, closing
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse

HERE = Path(__file__).parent
BASELINES = HERE / "baselines"
DB_PATH = Path(os.environ.get("POLICY_SITE_DB", HERE / "policy_site.db"))
PASSCODE = os.environ.get("POLICY_SITE_PASSCODE", "")
MAX_POLICY = 60_000
COOKIE = "policy_editor"

PROVIDERS = {
    "codepilot": {"name": "CodePilot", "tagline": "Automated code review for modern teams", "accent": "#7c9cff"},
    "financeparse": {"name": "FinanceParse", "tagline": "Invoices in, clean data out", "accent": "#3fd0a6"},
    "supportflow": {"name": "SupportFlow", "tagline": "Every ticket, routed right", "accent": "#f4a259"},
    "docmind": {"name": "DocMind", "tagline": "Understand every document", "accent": "#c792ea"},
}

SUGGESTIONS = [
    ("AI training", "We may use customer content to train and improve our AI models."),
    ("AI training (opt-out)", "We may use customer content to improve our models unless you opt out in your account settings."),
    ("Retention", "We retain customer content for 365 days."),
    ("Retention", "Customer content may be retained for as long as necessary for our business purposes."),
    ("Sharing", "We may share customer content with our marketing partners."),
    ("Human review", "Our staff may review customer content to improve the quality of our services."),
    ("Unclear wording", "We may keep some customer information for an extended period."),
]

editors: dict[str, float] = {}


def db():
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init():
    with closing(db()) as connection, connection:
        connection.execute("""CREATE TABLE IF NOT EXISTS revisions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, slug TEXT NOT NULL, number INTEGER NOT NULL, content TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '', author TEXT NOT NULL, published_at TEXT NOT NULL, UNIQUE(slug, number))""")
        for slug in PROVIDERS:
            if not connection.execute("SELECT 1 FROM revisions WHERE slug = ?", (slug,)).fetchone():
                publish(connection, slug, baseline(slug), "Baseline terms", "baseline")


def baseline(slug):
    return (BASELINES / f"{slug}.md").read_text(encoding="utf-8")


def publish(connection, slug, content, note, author):
    number = (connection.execute("SELECT MAX(number) FROM revisions WHERE slug = ?", (slug,)).fetchone()[0] or 0) + 1
    connection.execute("INSERT INTO revisions (slug, number, content, note, author, published_at) VALUES (?, ?, ?, ?, ?, ?)",
                       (slug, number, content, note[:200], author, datetime.now(timezone.utc).isoformat(timespec="seconds")))
    return number


def current(slug):
    with closing(db()) as connection:
        return connection.execute("SELECT * FROM revisions WHERE slug = ? ORDER BY number DESC LIMIT 1", (slug,)).fetchone()


def revisions(slug):
    with closing(db()) as connection:
        return connection.execute("SELECT * FROM revisions WHERE slug = ? ORDER BY number DESC", (slug,)).fetchall()


def provider(slug):
    if slug not in PROVIDERS:
        raise HTTPException(404, "Unknown service")
    return PROVIDERS[slug]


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


def is_editor(request):
    token = request.cookies.get(COOKIE)
    return bool(token and editors.get(token, 0) > time.monotonic())


def page(title, body, *, accent="#7c9cff", request=None):
    signed_in = request is not None and is_editor(request)
    return HTMLResponse(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title>
<style>
:root {{ --accent: {accent}; --ink: #e9edf5; --muted: #8d97ab; --line: #232a38; --bg: #0b0e14; --panel: #11151e; }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: var(--bg); color: var(--ink); font: 16px/1.65 ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif; }}
a {{ color: var(--accent); }}
.bar {{ display: flex; justify-content: space-between; align-items: center; gap: 16px; padding: 14px clamp(16px, 4vw, 48px);
  border-bottom: 1px solid var(--line); font-size: 13px; color: var(--muted); }}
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
.row {{ display: flex; gap: 10px; flex-wrap: wrap; align-items: center; margin: 14px 0; }}
.ideas {{ display: grid; gap: 8px; margin: 18px 0 28px; }}
.idea {{ text-align: left; display: flex; gap: 12px; align-items: baseline; }}
.idea span {{ color: var(--muted); font-size: 12px; min-width: 120px; text-transform: uppercase; letter-spacing: .06em; }}
.rev {{ border-top: 1px solid var(--line); padding: 16px 0; }}
.diff {{ font: 13px/1.6 ui-monospace, Consolas, monospace; white-space: pre-wrap; background: #0e1219; border-radius: 10px; padding: 12px; overflow-x: auto; }}
.add {{ color: #6be6b4; }} .del {{ color: #ff8a8a; text-decoration: line-through; }}
.notice {{ padding: 12px 16px; border-radius: 10px; border: 1px solid var(--line); background: var(--panel); color: var(--muted); }}
</style></head><body>
<div class="bar"><span><strong>Policy Sandbox</strong> · fictional services for testing Privora</span>
<span><a href="/">All services</a>{' · signed in' if signed_in else ''}</span></div>
<div class="wrap">{body}</div></body></html>""", headers={"Cache-Control": "no-store"})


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
    cards = "".join(
        f'<a class="card" style="--c:{meta["accent"]}" href="/p/{slug}/privacy"><strong>{meta["name"]}</strong>'
        f'<small>{meta["tagline"]}</small><small>Revision {current(slug)["number"]}</small></a>'
        for slug, meta in PROVIDERS.items())
    return page("Policy Sandbox", f"""<h1>Service terms</h1>
<p class="meta">Four fictional AI services publish their privacy and data-use terms here. Anyone can read them.
Signed-in testers can publish a new revision, exactly like a real provider updating its website.</p>
<div class="cards">{cards}</div>""", request=request)


@app.get("/p/{slug}/privacy", response_class=HTMLResponse)
def policy(slug: str, request: Request):
    meta = provider(slug)
    revision = current(slug)
    links = f'<a href="/p/{slug}/history">Revision history</a> · <a href="/edit/{slug}">Edit</a>'
    return page(f"{meta['name']} · Privacy and data use", f"""<div class="brand"><span class="dot"></span><span class="meta">{meta['name']}</span></div>
<p class="meta">Revision {revision['number']} · published {revision['published_at']} · {links}</p>
<main>{render_markdown(revision['content'])}</main>""", accent=meta["accent"], request=request)


@app.get("/p/{slug}/history", response_class=HTMLResponse)
def history(slug: str, request: Request):
    meta = provider(slug)
    rows = revisions(slug)
    blocks = []
    for index, row in enumerate(rows):
        older = rows[index + 1]["content"] if index + 1 < len(rows) else ""
        diff = [line for line in difflib.ndiff(older.splitlines(), row["content"].splitlines()) if line[:1] in "+-"]
        shown = "\n".join(f'<span class="{"add" if line[0] == "+" else "del"}">{html.escape(line[2:])}</span>' for line in diff[:40])
        blocks.append(f"""<div class="rev"><strong>Revision {row['number']}</strong> <span class="meta">· {row['published_at']} · {html.escape(row['author'])}
{(' · ' + html.escape(row['note'])) if row['note'] else ''}</span>{f'<div class="diff">{shown}</div>' if older and shown else ''}</div>""")
    return page(f"{meta['name']} · History", f'<h1>{meta["name"]} revisions</h1><p><a href="/p/{slug}/privacy">Current terms</a></p>{"".join(blocks)}',
                accent=meta["accent"], request=request)


@app.get("/edit/{slug}", response_class=HTMLResponse)
def editor(slug: str, request: Request, saved: int | None = None):
    meta = provider(slug)
    if not is_editor(request):
        return page("Sign in", f"""<h1>Sign in to edit</h1><p class="meta">Testers receive a passcode from the Privora team.</p>
<form method="post" action="/login"><input type="hidden" name="next" value="/edit/{slug}">
<div class="row"><input type="password" name="passcode" placeholder="Passcode" autocomplete="current-password" required></div>
<button class="primary">Sign in</button></form>""", accent=meta["accent"], request=request)
    revision = current(slug)
    ideas = "".join(f'<button type="button" class="idea" data-text="{html.escape(text)}"><span>{html.escape(label)}</span>{html.escape(text)}</button>'
                    for label, text in SUGGESTIONS)
    banner = f'<p class="notice">Revision {saved} is live at <a href="/p/{slug}/privacy">/p/{slug}/privacy</a>.</p>' if saved else ""
    return page(f"Edit {meta['name']}", f"""<div class="brand"><span class="dot"></span><span class="meta">{meta['name']}</span></div>
<h1>Edit the terms</h1>{banner}
<p class="meta">Change anything, in your own words. Publishing replaces the public page immediately. Privora is not told;
it notices the same way it would notice a real provider's update.</p>
<form method="post" action="/edit/{slug}/publish">
<textarea name="content" id="content" spellcheck="true">{html.escape(revision['content'])}</textarea>
<details><summary class="meta">Need an idea? Click one to add it to the end of the document.</summary><div class="ideas">{ideas}</div></details>
<div class="row"><input type="text" name="note" placeholder="Optional note for the revision history" maxlength="200"></div>
<div class="row"><button class="primary">Publish revision</button></div></form>
<form method="post" action="/edit/{slug}/revert"><button>Revert to the original terms</button></form>
<script>
document.querySelectorAll('.idea').forEach(function (button) {{
  button.addEventListener('click', function () {{
    var area = document.getElementById('content');
    area.value = area.value.replace(/\\s*$/, '') + '\\n\\n' + button.dataset.text + '\\n';
    area.focus(); area.scrollTop = area.scrollHeight;
  }});
}});
</script>""", accent=meta["accent"], request=request)


@app.post("/login")
def login(passcode: str = Form(...), next: str = Form("/")):
    if not PASSCODE or not secrets.compare_digest(passcode.encode(), PASSCODE.encode()):
        raise HTTPException(401, "Wrong passcode")
    token = secrets.token_urlsafe(24)
    editors[token] = time.monotonic() + 12 * 3600
    target = next if re.fullmatch(r"/edit/[a-z]+", next) else "/"
    response = RedirectResponse(target, status_code=303)
    response.set_cookie(COOKIE, token, httponly=True, samesite="lax", max_age=12 * 3600)
    return response


@app.post("/edit/{slug}/publish")
def publish_revision(slug: str, request: Request, content: str = Form(...), note: str = Form("")):
    provider(slug)
    if not is_editor(request):
        raise HTTPException(401, "Sign in first")
    content = content.replace("\r\n", "\n").strip()
    if len(content) < 40 or len(content) > MAX_POLICY:   # checked before the closing newline is added
        raise HTTPException(422, "The terms must be between 40 and 60,000 characters")
    content += "\n"
    with closing(db()) as connection, connection:
        number = publish(connection, slug, content, note, "tester")
    return RedirectResponse(f"/edit/{slug}?saved={number}", status_code=303)


@app.post("/edit/{slug}/revert")
def revert(slug: str, request: Request):
    provider(slug)
    if not is_editor(request):
        raise HTTPException(401, "Sign in first")
    with closing(db()) as connection, connection:
        number = publish(connection, slug, baseline(slug), "Reverted to the original terms", "tester")
    return RedirectResponse(f"/edit/{slug}?saved={number}", status_code=303)
