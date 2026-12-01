"""Workspace registry: the trusted configuration for one Privora instance.

A workspace file (TOML) declares the organisation's rule, data sources, providers,
actors, registered resources and workflows. It is the only place classifications and
bindings come from; MCP clients can reference IDs but never define them.
"""
import hashlib
import os
import re
import tomllib
from pathlib import Path, PurePosixPath
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select

from .claims import EXTENDED_DIMENSIONS, REGIONS
from .db import Rule, Service
from .processors import PROCESSORS as _PROCESSOR_FUNCTIONS
from .live_models import LiveIdentity, LiveResource, LiveSource
from .models import Actor, RuleVersion, Workflow

Id = Field(pattern=r"^[a-z][a-z0-9_-]{0,79}$")
DIMENSION_VALUES = {
    "training": {"PROHIBITED", "OPT_IN", "OPT_OUT", "PERMITTED"},
    "sharing": {"NONE", "SERVICE_PROVIDERS_ONLY", "PARTNERS", "SALE"},
    "human_review": {"NONE", "ABUSE_ONLY", "PERMITTED"},
    # Extended topics (proposed, awaiting approval; off unless workspace.extended_dimensions = true).
    "residency": set(REGIONS),
    "secondary_use": {"NONE", "WITH_CONSENT", "AGGREGATED", "PERMITTED", "ADVERTISING"},
    "deletion": {"VERIFIED", "UNVERIFIED", "NOT_COMMITTED"},
    "opt_out": {"ACCOUNT", "PER_USER", "NONE"},
}
# Every processor the receiving services offer (privora/processors.py is the single list).
PROCESSORS = frozenset(_PROCESSOR_FUNCTIONS)
VAULT_SUFFIXES = {".md", ".txt", ".py", ".js", ".ts", ".sql", ".csv", ".json", ".eml"}
MAX_VAULT_BYTES = 64_000


class WorkspaceInfo(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,30}$")
    name: str
    environment: Literal["production", "sandbox"]
    auto_authorize: bool = False
    check_seconds: int = Field(900, ge=2, le=86_400)
    stale_seconds: int = Field(3600, ge=30, le=604_800)
    task_ttl_minutes: int = Field(240, ge=1, le=10_080)
    # Approved 2026-12-02: allow rule versions to set requirements on residency, secondary use, deletion and
    # opt-out scope. Off unless the workspace file sets it; with it off such a rule is refused and nothing changes.
    extended_dimensions: bool = False
    # Approved 2026-12-02: move held confidential work to a workflow's pre-approved alternative provider when
    # the rule allows that provider now. Off unless the workspace file sets it: held work only waits.
    reroute: bool = False
    # Approved 2026-12-02: let a reviewer ask Claude for a suggested reading of unclear wording. Needs
    # ANTHROPIC_API_KEY too. Suggestions are shown only; no decision reads them.
    reading_suggestions: bool = False
    # Keep work moving overnight (proposed, awaiting approval). Off unless business_hours is set ("09:00-18:00",
    # in `timezone`, on `business_days`). Then held work never expires outside those hours: its expiry moves to
    # the next opening plus morning_grace_minutes, and a morning briefing of what's waiting is published.
    business_hours: str | None = Field(None, pattern=r"^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d$")
    business_days: str = "mon-fri"
    timezone: str = "UTC"
    morning_grace_minutes: int = Field(120, ge=0, le=1440)
    # Proposed, awaiting approval: a workflow may send a redacted copy of held work once it has waited longer
    # than its max_hold_minutes (when_held_too_long = "redact"). Off by default; with it off that is refused.
    redacted_fallback: bool = False
    # Upcoming terms changes: the review deadline is this many days before the new terms take effect.
    review_lead_days: int = Field(7, ge=0, le=90)

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value):
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"Unknown time zone {value!r}; use a name such as Asia/Kolkata or Europe/London") from None
        return value

    @field_validator("business_days")
    @classmethod
    def known_days(cls, value):
        from .continuity import parse_days
        parse_days(value)
        return value

    @field_validator("business_hours")
    @classmethod
    def opens_before_closing(cls, value):
        if value is not None:
            start, end = value.split("-")
            if start >= end:
                raise ValueError("business_hours must open before it closes on the same day, for example 09:00-18:00")
        return value


class ConfidentialRequirements(BaseModel):
    training: list[str]
    retention_max_days: int = Field(ge=0)
    sharing: list[str]
    human_review: list[str]
    # Extended topics: absent means not enforced. A list names the readings that meet the rule.
    residency: list[str] | None = None
    secondary_use: list[str] | None = None
    deletion: list[str] | None = None
    opt_out: list[str] | None = None

    @model_validator(mode="after")
    def known_values(self):
        for name in ("training", "sharing", "human_review", *EXTENDED_DIMENSIONS):
            values = getattr(self, name)
            if values is None:
                continue
            if not values:
                raise ValueError(f"{name} needs at least one accepted value, or leave it out to not enforce it")
            unknown = set(values) - DIMENSION_VALUES[name]
            if unknown:
                raise ValueError(f"Unknown {name} values: {sorted(unknown)}")
        return self

    def extended(self):
        return [name for name in EXTENDED_DIMENSIONS if getattr(self, name) is not None]

    def as_requirements(self):
        """The CONFIDENTIAL map stored in a rule version. Topics that aren't enforced are left out, so a rule
        without extended requirements is stored exactly as before they existed."""
        return self.model_dump(exclude_none=True)


class RuleConfig(BaseModel):
    id: str = Id
    version: int = Field(ge=1)
    summary: str = ""
    confidential: ConfidentialRequirements
    public_allowed: bool = True

    def requirements(self):
        return {"CONFIDENTIAL": self.confidential.as_requirements(), "PUBLIC": {"allow": self.public_allowed}}


class SourceConfig(BaseModel):
    id: str = Id
    name: str
    kind: Literal["vault", "github"]
    root: str = ""
    repo: str = ""
    policy_url: str = ""
    fixture: bool = False


class ProviderConfig(BaseModel):
    id: str = Id
    name: str
    category: str = ""
    description: str = ""
    policy_url: str
    fixture: bool = False
    # Empty for a provider that is monitored but not yet used by any workflow.
    processors: list[str] = []
    # Who actually processes delivered work: Privora's local receiving service ("local"),
    # or the provider's real API ("anthropic", which falls back to the local service).
    receiver: Literal["local", "anthropic"] = "local"
    # Used by transition plans: where a deletion request goes, and the provider's own page for opting out of
    # training. Both are optional and come only from this trusted file.
    privacy_contact: str = Field("", max_length=200)
    opt_out_url: str = Field("", max_length=500)

    @field_validator("opt_out_url")
    @classmethod
    def https_only(cls, value):
        if value and urlsplit(value).scheme != "https":
            raise ValueError("opt_out_url must be an https:// address")
        return value

    @field_validator("processors")
    @classmethod
    def known_processors(cls, value):
        if set(value) - PROCESSORS:
            raise ValueError(f"Unknown processors: {sorted(set(value) - PROCESSORS)}")
        return value


class ActorConfig(BaseModel):
    id: str = Id
    name: str
    department: str = ""
    title: str = ""


class ResourceConfig(BaseModel):
    id: str = Id
    source: str
    path: str
    classification: Literal["PUBLIC", "CONFIDENTIAL"]
    title: str = ""
    commit: str = ""


class WorkflowConfig(BaseModel):
    id: str = Id
    name: str
    actor: str
    provider: str
    operation: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    processor: str
    resources: list[str] = Field(min_length=1)
    # Other providers, in order of preference, that may take this workflow's held confidential work
    # (used only with workspace.reroute = true). Listing one here is the approval; each is still checked
    # by the engine at the time, exactly like the workflow's own provider.
    alternatives: list[str] = Field(default=[], max_length=5)
    # Keep work moving: after held confidential work has waited this long, do `when_held_too_long`:
    #   "escalate"  keep waiting and publish work.overdue (email, Slack, on-call webhooks)
    #   "cancel"    stop it cleanly (CANCELLED, reason HOLD_LIMIT_REACHED) so the agent can do something else
    #   "redact"    send a redacted copy to the same provider, treated as public data (needs
    #               workspace.redacted_fallback; refused when the redaction finds anything it isn't sure of)
    max_hold_minutes: int | None = Field(None, ge=1, le=10_080)
    when_held_too_long: Literal["escalate", "cancel", "redact"] = "escalate"


class Registry(BaseModel):
    workspace: WorkspaceInfo
    rule: RuleConfig
    sources: list[SourceConfig] = []
    providers: list[ProviderConfig] = []
    actors: list[ActorConfig] = []
    resources: list[ResourceConfig] = []
    workflows: list[WorkflowConfig] = []

    @model_validator(mode="after")
    def consistent(self):
        if self.rule.confidential.extended() and not self.workspace.extended_dimensions:
            raise ValueError(f"The rule sets requirements on {', '.join(self.rule.confidential.extended())}, which need "
                             "workspace.extended_dimensions = true")
        ids = [item.id for group in (self.sources, self.providers) for item in group]
        if len(ids) != len(set(ids)):
            raise ValueError("Source and provider IDs must be unique")
        sources = {item.id: item for item in self.sources}
        providers = {item.id: item for item in self.providers}
        actors = {item.id for item in self.actors}
        resources = {item.id: item for item in self.resources}
        for resource in self.resources:
            if resource.source not in sources:
                raise ValueError(f"Resource {resource.id} uses unknown source {resource.source}")
        for workflow in self.workflows:
            if workflow.actor not in actors or workflow.provider not in providers:
                raise ValueError(f"Workflow {workflow.id} references an unknown actor or provider")
            if workflow.processor not in providers[workflow.provider].processors:
                raise ValueError(f"Provider {workflow.provider} does not offer {workflow.processor}")
            missing = [item for item in workflow.resources if item not in resources]
            if missing:
                raise ValueError(f"Workflow {workflow.id} references unknown resources {missing}")
            if len(set(workflow.alternatives)) != len(workflow.alternatives) or workflow.provider in workflow.alternatives:
                raise ValueError(f"Workflow {workflow.id} lists an alternative twice, or its own provider")
            if workflow.when_held_too_long == "redact" and not self.workspace.redacted_fallback:
                raise ValueError(f"Workflow {workflow.id} sends a redacted copy when held too long, which needs "
                                 "workspace.redacted_fallback = true (proposed, awaiting approval)")
            for alternative in workflow.alternatives:
                if alternative not in providers:
                    raise ValueError(f"Workflow {workflow.id} lists unknown alternative provider {alternative}")
                if workflow.processor not in providers[alternative].processors:
                    raise ValueError(f"Alternative provider {alternative} does not offer {workflow.processor} "
                                     f"for workflow {workflow.id}")
        return self

    def provider(self, provider_id):
        return next((item for item in self.providers if item.id == provider_id), None)

    def workflow(self, workflow_id):
        return next((item for item in self.workflows if item.id == workflow_id), None)

    def source(self, source_id):
        return next((item for item in self.sources if item.id == source_id), None)

    def monitored(self):
        """Every policy URL this instance watches, keyed by service ID."""
        watched = {item.id: item for item in self.providers}
        watched.update({item.id: item for item in self.sources if item.policy_url})
        return watched


def load_registry(path):
    path = Path(path)
    with path.open("rb") as handle:
        registry = Registry.model_validate(tomllib.load(handle))
    registry._base = path.parent  # type: ignore[attr-defined]
    use_public_policy_site(registry, os.environ.get("PRIVORA_POLICY_SITE", ""))
    return registry


FIXTURE_POLICY = re.compile(r"^https://127\.0\.0\.1(?::\d+)?(/p/[a-z0-9-]{1,40}/privacy)$")


def use_public_policy_site(registry, base):
    """Read the Sandbox's fixture providers from the public Policy Sandbox site instead of the local one.

    `base` is the site's public address (for example https://privora-policy-sandbox.onrender.com). Only
    providers marked `fixture = true` with a local /p/<slug>/privacy address are moved; they are then fetched
    like any real provider (public IP, robots.txt, allowlisted host)."""
    if not base:
        return
    site = urlsplit(base.strip())
    if (site.scheme != "https" or not site.hostname or "." not in site.hostname or site.port not in (None, 443)
            or site.path not in ("", "/") or site.query or site.username
            or re.fullmatch(r"[\d.]+|localhost", site.hostname)):
        raise ValueError("PRIVORA_POLICY_SITE must be the public https:// address of the Policy Sandbox site")
    for provider in registry.providers:
        match = FIXTURE_POLICY.match(provider.policy_url) if provider.fixture else None
        if match:
            provider.policy_url, provider.fixture = f"https://{site.hostname}{match.group(1)}", False


def vault_path(root, relative):
    parts = PurePosixPath(relative).parts
    if (not parts or any(part in {".", ".."} or not re.fullmatch(r"[A-Za-z0-9_.-]+", part) for part in parts)
            or PurePosixPath(relative).suffix.lower() not in VAULT_SUFFIXES):
        raise ValueError(f"Unsupported vault path {relative}")
    target = (Path(root) / Path(*parts)).resolve()
    if Path(root).resolve() not in target.parents:
        raise ValueError(f"Vault path escapes its root: {relative}")
    return target


def vault_root(registry, source):
    root = Path(source.root)
    return root if root.is_absolute() else (getattr(registry, "_base", Path(".")) / root)


def content_sha1(data):
    return hashlib.sha1(data).hexdigest()


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def sync_registry(db, registry, *, actor_tokens=None, url_check=None):
    """Make the database match the registry. Safe to run on every start.

    Policy state (versions, approvals, observations) is never touched here; only
    configuration rows are created or updated.
    """
    actor_tokens = actor_tokens or {}
    if db.get(LiveIdentity, 1) is None:
        db.add(LiveIdentity(id=1))
    rule = db.get(Rule, registry.rule.id)
    if rule is None:
        rule = Rule(id=registry.rule.id, no_training="PROHIBITED" in registry.rule.confidential.training,
                    allow_public=registry.rule.public_allowed)
        db.add(rule)
        db.flush()
    existing_rule = db.get(RuleVersion, (registry.rule.id, registry.rule.version))
    if existing_rule is None:
        db.add(RuleVersion(rule_id=registry.rule.id, version=registry.rule.version, summary=registry.rule.summary,
                           requirements=registry.rule.requirements(), created_by="config",
                           reason="Defined in the workspace registry file"))
        db.flush()
    elif existing_rule.requirements != registry.rule.requirements():
        raise ValueError(f"Rule version {registry.rule.version} already exists with different requirements: a published "
                         "rule version cannot change (versions may also be created in the dashboard). "
                         "Use a higher version number in the registry file.")
    # The registry file supplies the starting rule. Versions created later in the dashboard are newer
    # and win; a higher version in the file wins over them in turn.
    if rule.current_version is None or registry.rule.version > rule.current_version:
        rule.current_version = registry.rule.version
    current = db.get(RuleVersion, (rule.id, rule.current_version))
    rule.allow_public = bool(current.requirements["PUBLIC"]["allow"]) if current else registry.rule.public_allowed

    for source in registry.sources:
        _service(db, source.id, source.name, "SOURCE", source.policy_url, source.fixture, url_check)
    for provider in registry.providers:
        _service(db, provider.id, provider.name, "PROVIDER", provider.policy_url, provider.fixture, url_check)

    for actor in registry.actors:
        row = db.get(Actor, actor.id) or Actor(id=actor.id)
        row.display_name, row.department, row.title = actor.name, actor.department, actor.title
        if actor.id in actor_tokens:
            row.token_hash = token_hash(actor_tokens[actor.id])
        db.add(row)

    for resource in registry.resources:
        source = registry.source(resource.source)
        if source.kind == "vault":
            data = vault_path(vault_root(registry, source), resource.path).read_bytes()
            if not data.strip() or len(data) > MAX_VAULT_BYTES or b"\x00" in data:
                raise ValueError(f"Vault document {resource.path} is empty, binary or too large")
            repository, commit, kind = f"vault:{source.id}", content_sha1(data), "VAULT"
        else:
            repository, commit, kind = source.repo, resource.commit, "GITHUB"
        row = db.get(LiveResource, resource.id) or LiveResource(id=resource.id)
        row.service_id, row.repository, row.path, row.commit = source.id, repository, resource.path, commit
        row.classification, row.source_kind, row.title = resource.classification, kind, resource.title or resource.path
        db.add(row)
    db.flush()

    for workflow in registry.workflows:
        row = db.get(Workflow, workflow.id) or Workflow(id=workflow.id)
        row.name, row.actor_id, row.provider_id = workflow.name, workflow.actor, workflow.provider
        row.operation, row.processor, row.rule_id = workflow.operation, workflow.processor, registry.rule.id
        row.resource_ids, row.enabled = list(workflow.resources), True
        db.add(row)
    configured = {item.id for item in registry.workflows}
    for row in db.scalars(select(Workflow)):
        if row.id not in configured:
            row.enabled = False


def _service(db, service_id, name, kind, policy_url, fixture, url_check):
    service = db.get(Service, service_id)
    if service is None:
        service = Service(id=service_id, name=name, source=policy_url or f"internal://{service_id}", kind=kind)
        db.add(service)
        db.flush()
    service.name, service.kind = name, kind
    if not policy_url:
        return
    if url_check:
        url_check(policy_url, fixture)
    source = db.get(LiveSource, service_id)
    if source is None:
        db.add(LiveSource(service_id=service_id, configured_url=policy_url, fixture=fixture))
    elif source.configured_url != policy_url or source.fixture != fixture:
        # A different URL is a different document: start its history again from the next fetch.
        source.configured_url, source.fixture, source.fetch_status = policy_url, fixture, "PENDING"
