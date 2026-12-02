"""I9 · Slack chat-ops (approved 2026-12-02): policy changes as Block Kit messages with three buttons.

"Open in Privora" links to the change page. "Keep held" records who said so and changes nothing (the work is already
held). "Request approval" records it, emails the reviewers when email is set up, and replies with the change page's
link. No button approves: approving needs the person's Privora sign-in and written evidence on that page.

Off unless LIVE_SLACK_WEBHOOK is set; interactive callbacks are refused unless LIVE_SLACK_SIGNING_SECRET is set and
the request's Slack signature verifies (HMAC-SHA256, at most five minutes old). Clicks are written to a JSON-lines
log under the logs directory: a database table for them would be a schema change awaiting approval.
"""
import asyncio
import hashlib
import hmac
import json
import logging
import re
import time
from collections import deque
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx

from ..db import Change, now
from .text import change_sentence, clean, is_are, plural, topic_changes
from . import _events

LOG = logging.getLogger(__name__)
MAX_SKEW_SECONDS = 300
MAX_BODY_BYTES = 64_000
ACTIONS = {"privora_open": "OPENED", "privora_keep_held": "KEPT_HELD", "privora_request_approval": "APPROVAL_REQUESTED"}
SLACK_ID = re.compile(r"^[A-Z0-9]{2,20}$")


BOT_POST_URL = "https://slack.com/api/chat.postMessage"

class SignatureError(Exception):
    pass


def sign(secret, timestamp, body):
    base = b"v0:" + str(timestamp).encode() + b":" + body
    return "v0=" + hmac.new(secret.encode(), base, hashlib.sha256).hexdigest()


def verify(secret, headers, body, *, at=None):
    """Slack's request signing: `X-Slack-Signature: v0=hex(HMAC-SHA256(secret, "v0:{timestamp}:{body}"))`."""
    timestamp = headers.get("x-slack-request-timestamp") or ""
    signature = headers.get("x-slack-signature") or ""
    if not timestamp.isdigit() or not signature.startswith("v0="):
        raise SignatureError("missing signature")
    if abs((at if at is not None else time.time()) - int(timestamp)) > MAX_SKEW_SECONDS:
        raise SignatureError("stale request")
    if not hmac.compare_digest(sign(secret, timestamp, body), signature):
        raise SignatureError("bad signature")


def slack_text(value, limit=2900):
    """Text for a Block Kit field: Slack's control characters escaped so a name can't become a mention or link."""
    return clean(value, limit).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def blocks_for(change, *, workspace, link):
    service = slack_text(change.get("service"), 120)
    held = int(change.get("held") or 0)
    value = json.dumps({"change_id": change["id"], "workspace": workspace})
    fields = [{"type": "mrkdwn", "text": f"*{slack_text(topic, 60)}*\n{slack_text(before, 200)} → {slack_text(after, 200)}"}
              for topic, before, after in topic_changes(change.get("dimensions"))[:8]]
    blocks = [
        {"type": "header", "text": {"type": "plain_text", "text": clean(f"{change.get('service')} changed its terms", 140)}},
        {"type": "section", "text": {"type": "mrkdwn", "text": slack_text(change_sentence(change))}},
    ]
    if fields:
        blocks.append({"type": "section", "fields": fields})
    blocks += [
        {"type": "context", "elements": [{"type": "mrkdwn", "text":
            f"{slack_text(workspace, 40)} · version {change.get('previous_version')} → {change.get('version')} · "
            f"{plural(held, 'request')} {is_are(held)} held · approving needs a signed-in reviewer in Privora"}]},
        {"type": "actions", "block_id": f"privora_change_{change['id']}", "elements": [
            {"type": "button", "action_id": "privora_open", "text": {"type": "plain_text", "text": "Open in Privora"}, "url": link, "value": value},
            {"type": "button", "action_id": "privora_keep_held", "text": {"type": "plain_text", "text": "Keep held"}, "value": value},
            {"type": "button", "action_id": "privora_request_approval", "style": "primary",
             "text": {"type": "plain_text", "text": "Request approval"}, "value": value},
        ]},
    ]
    return {"text": f"{clean(change.get('service'))} changed its terms. {plural(held, 'request')} {is_are(held)} held. {link}",
            "blocks": blocks}


def slack_response_url(url):
    """Only Slack's own response URLs are called back; anything else in a payload is ignored."""
    try:
        parts = urlsplit(url or "")
    except ValueError:
        return False
    return parts.scheme == "https" and parts.hostname == "hooks.slack.com" and parts.port in (None, 443) and not parts.username


class SlackService:
    def __init__(self, ctx, email=None, *, transport=None):
        self.ctx, self.email, self.transport = ctx, email, transport
        self.settings = ctx.settings
        self.posted = set()
        self.seen = deque(maxlen=500)
        self.actions = deque(maxlen=200)
        self.pending = set()
        self.log_path = Path(self.settings.logs_dir) / f"{self.settings.workspace}-chatops.jsonl"

    @property
    def enabled(self):
        return bool(self.settings.slack_webhook or (self.settings.slack_bot_token and self.settings.slack_channel))

    @property
    def interactive(self):
        return bool(self.settings.slack_signing_secret)

    def link(self, change_id):
        return f"{self.settings.dashboard_url}/#/{self.settings.workspace}/changes/{change_id}"

    async def post_change(self, change_id, *, force=False):
        if not self.enabled:
            raise LookupError("Slack is off. Set LIVE_SLACK_WEBHOOK, or LIVE_SLACK_BOT_TOKEN and LIVE_SLACK_CHANNEL, "
                              "in the workspace env file.")
        if change_id in self.posted and not force:
            return False
        change = await self.ctx.endpoints.get("/api/changes/{change_id}", change_id=change_id)
        message = blocks_for(change, workspace=self.settings.workspace, link=self.link(change_id))
        await self.post(message)
        self.posted.add(change_id)
        return True

    async def post_notice(self, event, data):
        """A plain message for an event that needs attention (overdue, stopped, redacted copy, morning briefing)."""
        blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": slack_text(data["text"])}}]
        if event.get("link"):
            blocks.append({"type": "actions", "elements": [
                {"type": "button", "action_id": "privora_open", "text": {"type": "plain_text", "text": "Open in Privora"},
                 "url": event["link"]}]})
        await self.post({"text": clean(data["text"], 300), "blocks": blocks})

    async def post(self, message):
        """Post to the channel: as the app's bot when LIVE_SLACK_BOT_TOKEN is set, else through the incoming webhook."""
        if self.settings.slack_bot_token and self.settings.slack_channel:
            await self.post_as_bot(message)
        else:
            await self.send(self.settings.slack_webhook, message)

    async def post_as_bot(self, message):
        try:
            async with httpx.AsyncClient(timeout=5, transport=self.transport) as client:
                response = await client.post(BOT_POST_URL, json=message | {"channel": self.settings.slack_channel},
                                             headers={"Authorization": f"Bearer {self.settings.slack_bot_token}"})
        except httpx.HTTPError as error:
            raise ConnectionError(f"Slack couldn't be reached ({type(error).__name__})") from None
        try:
            answer = response.json()
        except ValueError:
            answer = {}
        if response.status_code >= 400 or not answer.get("ok"):
            # Slack's own error code only (e.g. not_in_channel, invalid_auth, missing_scope); never the token.
            raise ConnectionError(f"Slack refused the message ({answer.get('error') or f'HTTP {response.status_code}'})")

    async def send(self, url, message):
        try:
            async with httpx.AsyncClient(timeout=5, transport=self.transport) as client:
                response = await client.post(url, json=message)
        except httpx.HTTPError as error:
            raise ConnectionError(f"Slack couldn't be reached ({type(error).__name__})") from None
        if response.status_code >= 400:
            raise ConnectionError(f"Slack refused the message (HTTP {response.status_code})")

    async def on_event(self, event):
        data = _events.normalise(event)
        if self.enabled and event.get("type") in _events.ATTENTION and data.get("text"):
            await self.post_notice(event, data)
            return
        if not self.enabled or event.get("type") != "policy.changed" or not isinstance(data.get("change_id"), int):
            return
        change = await self.ctx.endpoints.get("/api/changes/{change_id}", change_id=data["change_id"])
        if change.get("enforcement") != "APPROVED" and change.get("previous_version") is not None:
            await self.post_change(data["change_id"])

    # ------------------------------------------------------------ interactive callbacks
    def record(self, entry):
        self.actions.appendleft(entry)
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as out:
                out.write(json.dumps(entry, default=str) + "\n")
        except OSError as error:
            LOG.warning("Chat-ops log couldn't be written (%s)", type(error).__name__)

    def history(self):
        return list(self.actions)

    async def interaction(self, headers, body):
        """Handle one verified Slack callback. Returns the recorded entry (or None for a repeat)."""
        if len(body) > MAX_BODY_BYTES:
            raise ValueError("Request too large")
        verify(self.settings.slack_signing_secret, headers, body)
        try:
            payload = json.loads(parse_qs(body.decode("utf-8"), strict_parsing=True)["payload"][0])
        except (KeyError, ValueError, UnicodeDecodeError):
            raise ValueError("Expected a Slack interaction payload") from None
        if payload.get("type") != "block_actions" or not payload.get("actions"):
            raise ValueError("Only button clicks are handled")
        action = payload["actions"][0]
        kind = ACTIONS.get(action.get("action_id"))
        if kind is None:
            raise ValueError("Unknown action")
        try:
            value = json.loads(action.get("value") or "{}")
            change_id = int(value["change_id"])
        except (ValueError, KeyError, TypeError):
            raise ValueError("The button carries no change") from None
        if value.get("workspace") != self.settings.workspace:
            raise ValueError("This button belongs to another workspace")
        user = payload.get("user") or {}
        user_id = str(user.get("id") or "")
        if not SLACK_ID.fullmatch(user_id):
            raise ValueError("The click names no Slack user")
        with self.ctx.db_factory() as db:
            if db.get(Change, change_id) is None:
                raise ValueError("Unknown policy change")
        key = (user_id, str(action.get("action_ts") or payload.get("trigger_id") or ""), kind, change_id)
        if key in self.seen:
            return None
        self.seen.append(key)
        entry = {"at": now().isoformat(), "workspace": self.settings.workspace, "change_id": change_id, "action": kind,
                 "slack_user_id": user_id, "slack_user": clean(user.get("username") or user.get("name") or "", 80),
                 "slack_team": clean((payload.get("team") or {}).get("id") or "", 20), "approved": False}
        self.record(entry)
        task = asyncio.get_running_loop().create_task(self.follow_up(entry, payload.get("response_url")))
        self.pending.add(task)
        task.add_done_callback(self.pending.discard)
        return entry

    async def follow_up(self, entry, response_url):
        """After answering Slack (within its 3 seconds): email the reviewers and reply in the channel."""
        link = self.link(entry["change_id"])
        who = f"<@{entry['slack_user_id']}>"
        text = None
        if entry["action"] == "KEPT_HELD":
            text = f"{who} chose to keep this work held. Nothing changes until a reviewer approves the terms in Privora: {link}"
        elif entry["action"] == "APPROVAL_REQUESTED":
            emailed = False
            if self.email is not None and self.settings.email_ready and self.settings.email_to:
                try:
                    await self.email.review_request(entry["change_id"], force=True)
                    emailed = True
                except Exception as error:  # noqa: BLE001 - the reply still goes out
                    LOG.warning("Review request email after a Slack click failed (%s)", type(error).__name__)
            text = (f"{who} asked for this change to be reviewed{' (reviewers were emailed)' if emailed else ''}. "
                    f"Approving needs a reviewer to sign in to Privora and write their evidence: {link}")
        if text and slack_response_url(response_url):
            try:
                await self.send(response_url, {"response_type": "in_channel", "replace_original": False, "text": text})
            except ConnectionError as error:
                LOG.warning("Slack reply failed (%s)", error)

    async def drain(self):
        # Forget finished tasks first: gathering only finished ones never yields, so their own discard callbacks
        # would never run and this loop would spin forever (see EventHub._prune).
        while True:
            self.pending.difference_update([task for task in self.pending if task.done()])
            if not self.pending:
                return
            await asyncio.gather(*list(self.pending), return_exceptions=True)
