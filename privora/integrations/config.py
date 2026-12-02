"""Integration settings, read from the same git-ignored workspace env file as the rest of the instance.

Every integration is off until its setting is present. Secrets are kept out of `repr` and never appear in errors.
"""
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlsplit

from dotenv import dotenv_values

EMAIL = re.compile(r"^[A-Za-z0-9._%+'-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,63}$")
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
VOICE_ID = re.compile(r"^[A-Za-z0-9]{8,40}$")
MODEL_ID = re.compile(r"^[a-z0-9_.-]{3,60}$")
ACTOR_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,79}$")

# A premade ElevenLabs voice, documented as the Agents Platform default. Override with ELEVENLABS_VOICE_ID.
DEFAULT_VOICE_ID = "cjVigY5qzO86Huf0OWal"
DEFAULT_TTS_MODEL = "eleven_multilingual_v2"


@dataclass(frozen=True)
class SmtpTarget:
    host: str
    port: int
    implicit_tls: bool
    username: str = field(default="", repr=False)
    password: str = field(default="", repr=False)

    @property
    def loopback(self):
        return self.host in LOOPBACK


def parse_smtp_url(url):
    """`smtps://user:pass@host:465` (TLS from the start) or `smtp://user:pass@host:587` (STARTTLS).

    Plain, unencrypted SMTP is accepted only to this machine (a local mail sink)."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise ValueError("LIVE_SMTP_URL is not a valid smtp:// or smtps:// address") from None
    if parts.scheme not in {"smtp", "smtps"} or not parts.hostname:
        raise ValueError("LIVE_SMTP_URL must start with smtp:// or smtps:// and name a host")
    if parts.path not in {"", "/"} or parts.query or parts.fragment:
        raise ValueError("LIVE_SMTP_URL takes only credentials, a host and a port")
    implicit = parts.scheme == "smtps"
    return SmtpTarget(host=parts.hostname, port=port or (465 if implicit else 587), implicit_tls=implicit,
                      username=unquote(parts.username or ""), password=unquote(parts.password or ""))


def check_outbound_url(url, name):
    """HTTPS anywhere, or plain HTTP to this machine only (local stand-ins and collectors)."""
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018 - raises on a bad port
    except ValueError:
        raise ValueError(f"{name} is not a valid address") from None
    if not parts.hostname or parts.scheme not in {"https", "http"} or (parts.scheme == "http" and parts.hostname not in LOOPBACK):
        raise ValueError(f"{name} must be an https:// address (or http:// on this machine)")
    if parts.username or parts.password:
        raise ValueError(f"{name} must not contain credentials")


def addresses(value, name):
    items = [item.strip() for item in (value or "").split(",") if item.strip()]
    bad = [item for item in items if not EMAIL.fullmatch(item)]
    if bad:
        raise ValueError(f"{name} has an address that isn't valid")
    return tuple(dict.fromkeys(items))


def people(value):
    """`LIVE_EMAIL_PEOPLE=ana=ana@example.com,ben=ben@example.com`: where each agent's owner reads mail."""
    result = {}
    for item in (value or "").split(","):
        if not item.strip():
            continue
        actor, _, address = item.partition("=")
        actor, address = actor.strip(), address.strip()
        if not ACTOR_ID.fullmatch(actor) or not EMAIL.fullmatch(address):
            raise ValueError("LIVE_EMAIL_PEOPLE entries look like actor_id=name@example.com")
        result[actor] = address
    return result


def flag(value, name, default):
    text = (value or "").strip().lower()
    if not text:
        return default
    if text in {"1", "true", "on", "yes"}:
        return True
    if text in {"0", "false", "off", "no"}:
        return False
    raise ValueError(f"{name} must be on or off")


@dataclass(frozen=True)
class IntegrationSettings:
    workspace: str = "live"
    dashboard_url: str = "http://127.0.0.1:3000"
    # I5 email
    smtp_url: str = field(default="", repr=False)
    email_from: str = ""
    email_to: tuple = ()
    email_people: dict = field(default_factory=dict)
    email_schedule: bool = True
    digest_hour_utc: int = 9
    weekly_weekday: int = 0  # Monday
    # I6 spoken alerts
    elevenlabs_api_key: str = field(default="", repr=False)
    elevenlabs_voice_id: str = DEFAULT_VOICE_ID
    elevenlabs_model: str = DEFAULT_TTS_MODEL
    voice_cache_dir: str = ""
    # I7 read-only voice agent (proposed, off unless a token is set)
    voice_agent_token: str = field(default="", repr=False)
    # I9 Slack (proposed, off unless configured)
    slack_webhook: str = field(default="", repr=False)
    slack_signing_secret: str = field(default="", repr=False)
    # Or post as the Slack app's bot (chat.postMessage) instead of an incoming webhook: an xoxb- token with chat:write,
    # and the channel to post in (#name or a channel ID). Used when both are set.
    slack_bot_token: str = field(default="", repr=False)
    slack_channel: str = ""
    # I10 decision logs
    decision_log: str = ""
    otlp_endpoint: str = ""
    logs_dir: str = "logs"

    # ------------------------------------------------------------- derived
    @property
    def smtp(self):
        return parse_smtp_url(self.smtp_url) if self.smtp_url else None

    @property
    def email_ready(self):
        return bool(self.smtp_url and self.email_from)

    @property
    def voice_ready(self):
        return bool(self.elevenlabs_api_key)

    def voice_missing(self):
        return [] if self.elevenlabs_api_key else ["ELEVENLABS_API_KEY"]

    def email_missing(self):
        return [name for name, value in (("LIVE_SMTP_URL", self.smtp_url), ("LIVE_EMAIL_FROM", self.email_from),
                                         ("LIVE_EMAIL_TO", self.email_to)) if not value]

    def cache_dir(self):
        return Path(self.voice_cache_dir or Path(self.logs_dir) / "voice-cache" / self.workspace)

    def validate(self, *, other_secrets=()):
        if self.smtp_url:
            parse_smtp_url(self.smtp_url)  # smtp:// to another machine must offer STARTTLS; the mailer checks at send time
        if self.email_from and not EMAIL.fullmatch(self.email_from):
            raise ValueError("LIVE_EMAIL_FROM isn't a valid address")
        if not 0 <= self.digest_hour_utc <= 23:
            raise ValueError("LIVE_EMAIL_DIGEST_HOUR must be 0-23 (UTC)")
        if not 0 <= self.weekly_weekday <= 6:
            raise ValueError("LIVE_EMAIL_WEEKLY_DAY must be 0 (Monday) to 6 (Sunday)")
        if not VOICE_ID.fullmatch(self.elevenlabs_voice_id):
            raise ValueError("ELEVENLABS_VOICE_ID must be an ElevenLabs voice ID")
        if not MODEL_ID.fullmatch(self.elevenlabs_model):
            raise ValueError("ELEVENLABS_MODEL must be a model ID such as eleven_multilingual_v2")
        if self.slack_webhook:
            check_outbound_url(self.slack_webhook, "LIVE_SLACK_WEBHOOK")
        if self.slack_bot_token or self.slack_channel:
            if not (self.slack_bot_token.startswith("xoxb-") and len(self.slack_bot_token) > 20):
                raise ValueError("LIVE_SLACK_BOT_TOKEN must be the app's bot token (it starts with xoxb-)")
            if not re.fullmatch(r"#[a-z0-9][a-z0-9._-]{0,79}|[CGD][A-Z0-9]{6,20}", self.slack_channel):
                raise ValueError("LIVE_SLACK_CHANNEL must be a channel name such as #privora-alerts, or a channel ID")
        if self.slack_signing_secret and len(self.slack_signing_secret) < 16:
            raise ValueError("LIVE_SLACK_SIGNING_SECRET looks too short")
        if self.otlp_endpoint:
            check_outbound_url(self.otlp_endpoint, "LIVE_OTLP_ENDPOINT")
        if self.voice_agent_token:
            if len(self.voice_agent_token) < 24:
                raise ValueError("LIVE_VOICE_AGENT_TOKEN must be at least 24 characters")
            if self.voice_agent_token in set(other_secrets):
                raise ValueError("LIVE_VOICE_AGENT_TOKEN must differ from every other secret and token")
        return self


def int_setting(value, name, default):
    text = (value or "").strip()
    if not text:
        return default
    if not text.isdigit():
        raise ValueError(f"{name} must be a whole number")
    return int(text)


def from_values(values, *, workspace, dashboard_url):
    get = lambda key: (values.get(key) or "").strip()  # noqa: E731
    return IntegrationSettings(
        workspace=workspace, dashboard_url=dashboard_url.rstrip("/"),
        smtp_url=get("LIVE_SMTP_URL"), email_from=get("LIVE_EMAIL_FROM"),
        email_to=addresses(get("LIVE_EMAIL_TO"), "LIVE_EMAIL_TO"), email_people=people(get("LIVE_EMAIL_PEOPLE")),
        email_schedule=flag(get("LIVE_EMAIL_SCHEDULE"), "LIVE_EMAIL_SCHEDULE", True),
        digest_hour_utc=int_setting(get("LIVE_EMAIL_DIGEST_HOUR"), "LIVE_EMAIL_DIGEST_HOUR", 9),
        weekly_weekday=int_setting(get("LIVE_EMAIL_WEEKLY_DAY"), "LIVE_EMAIL_WEEKLY_DAY", 0),
        elevenlabs_api_key=get("ELEVENLABS_API_KEY"), elevenlabs_voice_id=get("ELEVENLABS_VOICE_ID") or DEFAULT_VOICE_ID,
        elevenlabs_model=get("ELEVENLABS_MODEL") or DEFAULT_TTS_MODEL, voice_cache_dir=get("LIVE_VOICE_CACHE"),
        voice_agent_token=get("LIVE_VOICE_AGENT_TOKEN"),
        slack_webhook=get("LIVE_SLACK_WEBHOOK"), slack_signing_secret=get("LIVE_SLACK_SIGNING_SECRET"),
        slack_bot_token=get("LIVE_SLACK_BOT_TOKEN"), slack_channel=get("LIVE_SLACK_CHANNEL"),
        decision_log=get("LIVE_DECISION_LOG"), otlp_endpoint=get("LIVE_OTLP_ENDPOINT"),
        logs_dir=get("LIVE_LOGS_DIR") or "logs",
    )


def load(settings):
    """Read the integration settings from the workspace env file named by PRIVORA_LIVE_CONFIG (none: all off)."""
    path = os.environ.get("PRIVORA_LIVE_CONFIG")
    values = dotenv_values(path, interpolate=False) if path and Path(path).is_file() else {}
    others = [settings.admin_secret, settings.mcp_secret, *settings.actor_tokens.values()]
    return from_values(values, workspace=settings.workspace, dashboard_url=settings.dashboard_url).validate(other_secrets=others)
