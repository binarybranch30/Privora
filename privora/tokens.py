"""Scoped automation tokens for inbound calls (n8n, scripts, a read-only voice agent).

Optional and off by default (`LIVE_AUTOMATION_TOKENS=on`). An administrator creates a token with a name
and scopes; the token is shown once and stored only as a SHA-256 hash. Revoking it takes effect on the
next request. Every use, allowed or refused, is recorded with the token's name.

Scopes are deliberately narrow, and none of them can approve terms, withdraw an approval, change the
rule, add or remove providers, or manage tokens: those stay with a signed-in person.

  read            GET the dashboard API (status, tasks, changes, services, audit export, notices)
  refresh         read a service's terms now; submit a vendor notice (which re-reads the terms)
  review:request  ask for a review of a service's current terms (publishes review.needed; changes nothing)
  tasks:cancel    cancel a queued or held task, or every task one policy change holds
"""
import hashlib
import re
import secrets
from datetime import datetime

from sqlalchemy import JSON, DateTime, Integer, String, func, select
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, now

SCOPES = ("read", "refresh", "review:request", "tasks:cancel")
PREFIX = "pvt_"
MAX_ACTIVE = 50
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._:/()-]{0,59}")
TOKEN_SHAPE = re.compile(r"pvt_[A-Za-z0-9_-]{30,80}")


class AutomationToken(Base):
    __tablename__ = "automation_tokens"
    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    name: Mapped[str] = mapped_column(String(60))
    scopes: Mapped[list] = mapped_column(JSON)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TokenUse(Base):
    """The audit of automation: which token did what, when, and whether it was allowed."""
    __tablename__ = "automation_token_uses"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_id: Mapped[str] = mapped_column(String(24), index=True)
    token_name: Mapped[str] = mapped_column(String(60))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    scope: Mapped[str] = mapped_column(String(24))
    method: Mapped[str] = mapped_column(String(8))
    path: Mapped[str] = mapped_column(String(200))
    outcome: Mapped[str] = mapped_column(String(16))          # ALLOWED, REFUSED
    detail: Mapped[str | None] = mapped_column(String(200))


class TokenError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def digest(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def check_request(name, scopes):
    """Validate a new token's name and scopes. Returns (name, sorted scopes)."""
    name = " ".join((name or "").split())
    if not NAME.fullmatch(name):
        raise TokenError(422, "Name the token in 1-60 letters, digits, spaces or . _ : / ( ) -")
    scopes = list(dict.fromkeys(scopes or []))
    unknown = [scope for scope in scopes if scope not in SCOPES]
    if not scopes or unknown:
        raise TokenError(422, f"Scopes must be some of {', '.join(SCOPES)}" + (f"; unknown: {', '.join(map(str, unknown))}" if unknown else ""))
    return name, sorted(scopes, key=SCOPES.index)


def issue(db, name, scopes):
    """Create a token. Returns (row, plaintext). The plaintext is never stored and can't be shown again."""
    name, scopes = check_request(name, scopes)
    active = db.scalar(select(func.count()).select_from(AutomationToken).where(AutomationToken.revoked_at.is_(None)))
    if active >= MAX_ACTIVE:
        raise TokenError(429, f"At most {MAX_ACTIVE} active tokens; revoke one first")
    if db.scalar(select(AutomationToken.id).where(AutomationToken.name == name, AutomationToken.revoked_at.is_(None))):
        raise TokenError(409, "An active token already has this name")
    plaintext = PREFIX + secrets.token_urlsafe(32)
    row = AutomationToken(id="tok_" + secrets.token_hex(8), name=name, scopes=scopes, token_hash=digest(plaintext))
    db.add(row)
    db.flush()
    return row, plaintext


def revoke(db, token_id):
    row = db.get(AutomationToken, token_id)
    if row is None or row.revoked_at is not None:
        raise TokenError(404, "Token not found")
    row.revoked_at = now()
    return row


def active(db):
    return list(db.scalars(select(AutomationToken).where(AutomationToken.revoked_at.is_(None)).order_by(AutomationToken.created_at)))


def view(row):
    return {"id": row.id, "name": row.name, "scopes": list(row.scopes), "created_at": row.created_at,
            "last_used_at": row.last_used_at}


def bearer(request):
    header = request.headers.get("authorization") or ""
    return header[7:].strip() if header[:7].lower() == "bearer " else ""


def authorize(db, token, scope, *, method, path):
    """Find an active token with `scope` and record the use. Returns the row.

    Raises TokenError(401) for an unknown or revoked token and (403) for a missing scope. Both
    refusals of a known token are recorded too, so the audit shows attempts as well as uses."""
    if not token or not TOKEN_SHAPE.fullmatch(token):
        raise TokenError(401, "Sign in to this workspace")
    row = db.scalar(select(AutomationToken).where(AutomationToken.token_hash == digest(token)))
    if row is None:
        raise TokenError(401, "Sign in to this workspace")
    path = path[:200]
    if row.revoked_at is not None:
        db.add(TokenUse(token_id=row.id, token_name=row.name, scope=scope, method=method, path=path,
                        outcome="REFUSED", detail="revoked"))
        raise TokenError(401, "This token was revoked")
    if scope not in (row.scopes or []):
        db.add(TokenUse(token_id=row.id, token_name=row.name, scope=scope, method=method, path=path,
                        outcome="REFUSED", detail=f"missing scope {scope}"))
        raise TokenError(403, f"This token does not have the {scope} scope")
    row.last_used_at = now()
    db.add(TokenUse(token_id=row.id, token_name=row.name, scope=scope, method=method, path=path, outcome="ALLOWED"))
    return row


def uses(db, limit=100, token_id=None):
    query = select(TokenUse).order_by(TokenUse.id.desc()).limit(max(1, min(limit, 500)))
    if token_id:
        query = query.where(TokenUse.token_id == token_id)
    return [{"id": row.id, "at": row.at, "token_id": row.token_id, "token_name": row.token_name, "scope": row.scope,
             "method": row.method, "path": row.path, "outcome": row.outcome, "detail": row.detail}
            for row in db.scalars(query)]
