import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy.engine import make_url

from .alerts import check_webhook_url
from .anthropic_receiver import DEFAULT_MODEL, MODEL_ID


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
    # Optional: POST a short message here when a policy change makes work wait (the URL may hold a secret).
    alert_webhook: str = field(default="", repr=False)
    dashboard_url: str = "http://127.0.0.1:3000"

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
            alert_webhook=(values.get("LIVE_ALERT_WEBHOOK") or "").strip(),
            dashboard_url=(values.get("LIVE_DASHBOARD_URL") or "").strip() or "http://127.0.0.1:3000",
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
        if self.alert_webhook:
            check_webhook_url(self.alert_webhook)
        weak = [actor for actor, token in self.actor_tokens.items() if len(token) < 24 or token in (self.admin_secret, self.mcp_secret)]
        if weak:
            raise ValueError(f"Actor tokens must be unique and at least 24 characters: {sorted(weak)}")


def load_actor_tokens(path, base=Path(".")):
    path = Path(path)
    path = path if path.is_absolute() else base / path
    if not path.is_file():
        raise ValueError("Actor token file was not found")
    tokens = {key.strip(): value.strip() for key, value in dotenv_values(path, interpolate=False).items() if value}
    if len(set(tokens.values())) != len(tokens):
        raise ValueError("Each actor needs its own token")
    return tokens
