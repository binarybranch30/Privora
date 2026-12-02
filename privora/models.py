"""Workspace models: actors, versioned rules, policy claims, workflows and durable tasks."""
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, now


class Actor(Base):
    __tablename__ = "actors"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(150))
    department: Mapped[str] = mapped_column(String(80), default="")
    title: Mapped[str] = mapped_column(String(120), default="")
    token_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class RuleVersion(Base):
    __tablename__ = "rule_versions"
    rule_id: Mapped[str] = mapped_column(ForeignKey("organization_rules.id"), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    requirements: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # Why this version exists and where it came from: "config" (registry file) or "dashboard".
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(40), nullable=True)


class PolicyClaim(Base):
    __tablename__ = "policy_claims"
    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("policy_versions.id"), index=True)
    dimension: Mapped[str] = mapped_column(String(24))
    value: Mapped[str | None] = mapped_column(String(40))
    quote: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))


class Workflow(Base):
    __tablename__ = "workflows"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    name: Mapped[str] = mapped_column(String(150))
    actor_id: Mapped[str] = mapped_column(ForeignKey("actors.id"), index=True)
    provider_id: Mapped[str] = mapped_column(ForeignKey("services.id"), index=True)
    operation: Mapped[str] = mapped_column(String(64))
    processor: Mapped[str] = mapped_column(String(40))
    rule_id: Mapped[str] = mapped_column(ForeignKey("organization_rules.id"))
    resource_ids: Mapped[list] = mapped_column(JSON)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (UniqueConstraint("actor_id", "client_task_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey("actors.id"), index=True)
    client_task_id: Mapped[str] = mapped_column(String(80))
    workflow_id: Mapped[str] = mapped_column(ForeignKey("workflows.id"), index=True)
    resource_id: Mapped[str] = mapped_column(ForeignKey("live_resources.id"))
    provider_id: Mapped[str] = mapped_column(ForeignKey("services.id"), index=True)
    classification: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(24), index=True)
    decision: Mapped[str | None] = mapped_column(String(24))
    reason: Mapped[str | None] = mapped_column(String(64))
    policy_change_id: Mapped[int | None] = mapped_column(ForeignKey("policy_changes.id"))
    policy_version: Mapped[int | None]
    rule_version: Mapped[int | None]
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    session_id: Mapped[str | None] = mapped_column(String(36), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # "REDACTED" while the task is queued to send a redacted copy after waiting past its workflow's hold limit.
    fallback: Mapped[str | None] = mapped_column(String(16))


class TaskEvent(Base):
    __tablename__ = "task_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    status: Mapped[str] = mapped_column(String(24))
    decision: Mapped[str | None] = mapped_column(String(24))
    reason: Mapped[str | None] = mapped_column(String(64))
    policy_change_id: Mapped[int | None] = mapped_column(ForeignKey("policy_changes.id"))
    policy_version: Mapped[int | None]
    rule_version: Mapped[int | None]
    trace: Mapped[list | None] = mapped_column(JSON)


class WorkloadSession(Base):
    __tablename__ = "workload_sessions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rate_per_min: Mapped[int] = mapped_column(Integer, default=30)
