import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy.engine import make_url

from .alerts import check_webhook_url
from .anthropic_receiver import DEFAULT_MODEL, MODEL_ID

SWITCH_ON = {"1", "on", "true", "yes"}


def switch(value):
    return (value or "").strip().lower() in SWITCH_ON


@dataclass(frozen=True)
class LiveSettings:
    database_url: str
    admin_secret: str
    mcp_secret: str
    policy_hosts: frozenset[str]
    github_command: str = ""
    github_token: str = ""
    github_repo: str = ""
    github_policy_url: str = ""
    fixture_ca: str = ""
    workspace: str = "live"
    registry_path: str = ""
    actor_tokens: dict = field(default_factory=dict)
    # Optional: send allowed work for providers with receiver = "anthropic" to the Anthropic API.
    anthropic_api_key: str = field(default="", repr=False)
    anthropic_model: str = DEFAULT_MODEL
    # Optional: Google Gemini for reading suggestions when no Anthropic key is set.
    gemini_api_key: str = field(default="", repr=False)
    gemini_model: str = "gemini-3.8-flash"
    # Optional: POST a short message here when a policy change makes work wait (the URL may hold a secret).
    alert_webhook: str = field(default="", repr=False)
    dashboard_url: str = "http://127.0.0.1:3000"
    # Integrations (proposed, awaiting approval; all off by default). See docs/API_CONTRACTS.md.
    event_hub: bool = False                                   # LIVE_EVENT_HUB=on: typed, signed outgoing events
    api_docs: bool = False                                    # LIVE_API_DOCS=on: serve /docs, /redoc and /openapi.json
    webhooks: str = field(default="", repr=False)             # LIVE_WEBHOOKS=name|https://url|events|secret;...
    automation_tokens: bool = False                           # LIVE_AUTOMATION_TOKENS=on: scoped API tokens
    notices: bool = False                                     # LIVE_NOTICES=on: vendor-notice inbox
    notice_senders: str = ""                                  # LIVE_NOTICE_SENDERS=service=domain,domain;...
    notice_imap_url: str = field(default="", repr=False)      # LIVE_NOTICE_IMAP=imaps://user:pass@host/INBOX
    notice_imap_seconds: int = 300
    smtp_url: str = field(default="", repr=False)             # LIVE_SMTP_URL (reported as configured, used by email)
    elevenlabs_api_key: str = field(default="", repr=False)   # ELEVENLABS_API_KEY (reported as configured, used by voice)
    # LIVE_CALENDAR_TOKEN (proposed, awaiting approval): lets a calendar app subscribe to /api/calendar/feed.ics?key=...
    calendar_token: str = field(default="", repr=False)
    # LIVE_MCP_PUBLIC_HOSTS (proposed, awaiting approval): extra host names the MCP endpoint answers to, for a tunnel
    # such as privora-demo.example.com, so claude.ai or ChatGPT connectors can reach /mcp/. Empty: loopback only.
    mcp_public_hosts: tuple = ()

    @classmethod
    def load(cls):
        path = Path(os.environ["PRIVORA_LIVE_CONFIG"])
        if not path.is_file():
            raise ValueError("Live settings file was not found")
        values = dotenv_values(path, interpolate=False)
        tokens_file = values.get("LIVE_ACTOR_TOKENS") or ""
        settings = cls(
            database_url=values["LIVE_DATABASE_URL"], admin_secret=values["LIVE_ADMIN_SECRET"],
            mcp_secret=values["LIVE_MCP_SECRET"],
            policy_hosts=frozenset(v.strip().lower() for v in (values.get("LIVE_POLICY_HOSTS") or "").split(",") if v.strip()),
            github_command=values.get("LIVE_GITHUB_COMMAND") or "", github_token=values.get("LIVE_GITHUB_TOKEN") or "",
            github_policy_url=values.get("LIVE_GITHUB_POLICY_URL") or "",
            github_repo=values.get("LIVE_GITHUB_REPO") or "",
            fixture_ca=values.get("LIVE_POLICY_FIXTURE_CA") or "",
            workspace=values.get("LIVE_WORKSPACE") or "live",
            registry_path=values.get("LIVE_REGISTRY") or "",
            actor_tokens=load_actor_tokens(tokens_file, base=path.parent) if tokens_file else {},
            anthropic_api_key=(values.get("ANTHROPIC_API_KEY") or "").strip(),
            anthropic_model=(values.get("ANTHROPIC_MODEL") or "").strip() or DEFAULT_MODEL,
            gemini_api_key=(values.get("GEMINI_API_KEY") or "").strip(),
            gemini_model=(values.get("GEMINI_MODEL") or "").strip() or "gemini-3.8-flash",
            alert_webhook=(values.get("LIVE_ALERT_WEBHOOK") or "").strip(),
            dashboard_url=(values.get("LIVE_DASHBOARD_URL") or "").strip() or "http://127.0.0.1:3000",
            event_hub=switch(values.get("LIVE_EVENT_HUB")),
            api_docs=switch(values.get("LIVE_API_DOCS")),
            webhooks=(values.get("LIVE_WEBHOOKS") or "").strip(),
            automation_tokens=switch(values.get("LIVE_AUTOMATION_TOKENS")),
            notices=switch(values.get("LIVE_NOTICES")),
            notice_senders=(values.get("LIVE_NOTICE_SENDERS") or "").strip(),
            notice_imap_url=(values.get("LIVE_NOTICE_IMAP") or "").strip(),
            notice_imap_seconds=seconds(values.get("LIVE_NOTICE_IMAP_SECONDS"), 300),
            smtp_url=(values.get("LIVE_SMTP_URL") or "").strip(),
            elevenlabs_api_key=(values.get("ELEVENLABS_API_KEY") or "").strip(),
            calendar_token=(values.get("LIVE_CALENDAR_TOKEN") or "").strip(),
            mcp_public_hosts=tuple(item.strip().lower() for item in (values.get("LIVE_MCP_PUBLIC_HOSTS") or "").split(",")
                                   if item.strip()),
        )
        settings.validate()
        return settings

    def validate(self):
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,30}", self.workspace):
            raise ValueError("LIVE_WORKSPACE must be a short lowercase identifier")
        db = make_url(self.database_url)
        expected = f"privora_{self.workspace}"
        if db.drivername != "postgresql+psycopg" or db.database != expected or db.username != expected:
            raise ValueError(f"Workspace '{self.workspace}' requires its dedicated PostgreSQL database and role named {expected}")
        if min(len(self.admin_secret), len(self.mcp_secret)) < 24 or self.admin_secret == self.mcp_secret:
            raise ValueError("Configure distinct admin and MCP secrets of at least 24 characters")
        if not MODEL_ID.fullmatch(self.anthropic_model):
            raise ValueError("ANTHROPIC_MODEL must be a model ID such as claude-sonnet-5-5")
        if not re.fullmatch(r"gemini-[a-z0-9.-]{1,60}", self.gemini_model):
            raise ValueError("GEMINI_MODEL must be a Gemini model ID such as gemini-3.8-flash")
        if self.alert_webhook:
            check_webhook_url(self.alert_webhook)
        if self.webhooks:
            from .events import parse_webhooks
            parse_webhooks(self.webhooks)
        if self.notice_senders or self.notice_imap_url:
            from .notices import parse_imap_url, parse_senders
            parse_senders(self.notice_senders)
            if self.notice_imap_url:
                parse_imap_url(self.notice_imap_url)
        if not 30 <= self.notice_imap_seconds <= 86400:
            raise ValueError("LIVE_NOTICE_IMAP_SECONDS must be between 30 and 86400")
        for host in self.mcp_public_hosts:
            if not re.fullmatch(r"(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host):
                raise ValueError("LIVE_MCP_PUBLIC_HOSTS must be host names such as privora-demo.example.com (no scheme, port or path)")
        if self.calendar_token and (len(self.calendar_token) < 24 or self.calendar_token in
                                    (self.admin_secret, self.mcp_secret, *self.actor_tokens.values())):
            raise ValueError("LIVE_CALENDAR_TOKEN must be at least 24 characters and differ from every other secret")
        weak = [actor for actor, token in self.actor_tokens.items() if len(token) < 24 or token in (self.admin_secret, self.mcp_secret)]
        if weak:
            raise ValueError(f"Actor tokens must be unique and at least 24 characters: {sorted(weak)}")


def seconds(value, default):
    try:
        return int(value) if value not in (None, "") else default
    except ValueError:
        raise ValueError("LIVE_NOTICE_IMAP_SECONDS must be a whole number of seconds") from None


def load_actor_tokens(path, base=Path(".")):
    path = Path(path)
    path = path if path.is_absolute() else base / path
    if not path.is_file():
        raise ValueError("Actor token file was not found")
    tokens = {key.strip(): value.strip() for key, value in dotenv_values(path, interpolate=False).items() if value}
    if len(set(tokens.values())) != len(tokens):
        raise ValueError("Each actor needs its own token")
    return tokens
