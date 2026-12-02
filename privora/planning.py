"""Transition plans: what to do before (and after) a provider's terms change.

A plan is computed, not stored. It combines what Privora already knows:

- the newest vendor notice with an effective date, and its preview of the new terms (privora/notices.py);
- the workflows that send confidential work to the provider, their hold limits and pre-approved alternatives,
  each alternative checked by the engine right now (read-only);
- how much work goes there (the last seven days), and what is held now;
- what was already sent under the old terms (delivered tasks with receipts), for a deletion request;
- whether the new terms say they reach back to content sent before (a quoted sentence, for a person to judge).

It ends in a checklist of actions with a status each. Nothing in a plan grants or changes a decision.

Deletion requests are the one thing stored here (`deletion_requests`): a draft written from the receipts, which
a person sends from their own mailbox and then marks sent, confirmed or refused. The draft lists request IDs,
times, sizes and SHA-256 fingerprints of what was sent, never the content.
"""
import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import JSON, Date, DateTime, Integer, String, Text, func, select
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, Receipt, Service, now
from .live_models import LiveResource
from .models import Task

PHASES = ("BEFORE", "AFTER")
STATUSES = ("DRAFT", "SENT", "CONFIRMED", "REFUSED", "WITHDRAWN")
MOVES = {"DRAFT": {"SENT", "WITHDRAWN"}, "SENT": {"CONFIRMED", "REFUSED", "WITHDRAWN"}}
FOLLOW_UP_DAYS = 30          # a month to answer, as under GDPR Article 12(3)
RECENT_DAYS = 30             # a notice whose date passed this recently still gets an "after" plan
MAX_LISTED = 200


class PlanError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class DeletionRequest(Base):
    __tablename__ = "deletion_requests"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    service_id: Mapped[str] = mapped_column(String(80), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    created_by: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(16), default="DRAFT")
    recipient: Mapped[str | None] = mapped_column(String(200))
    subject: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    task_count: Mapped[int] = mapped_column(Integer, default=0)
    byte_count: Mapped[int] = mapped_column(Integer, default=0)
    first_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    task_ids: Mapped[list] = mapped_column(JSON, default=list)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    follow_up_on: Mapped[date | None] = mapped_column(Date)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(String(500))


def _aware(value):
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _iso(value):
    value = _aware(value)
    return value.isoformat() if value else None


def _size(count):
    for unit in ("bytes", "KB", "MB", "GB"):
        if count < 1024 or unit == "GB":
            return f"{count:.0f} {unit}" if unit == "bytes" else f"{count:.1f} {unit}"
        count /= 1024
    return f"{count} bytes"


# --------------------------------------------------------------------------- facts
def notice_for(db, service_id, today=None):
    """The newest matched notice for this provider whose effective date is ahead, or passed in the last 30 days."""
    from .notices import VendorNotice
    today = today or now().date()
    return db.scalar(select(VendorNotice).where(VendorNotice.service_id == service_id,
                                                VendorNotice.effective_date >= today - timedelta(days=RECENT_DAYS))
                     .order_by(VendorNotice.effective_date.desc(), VendorNotice.recorded_at.desc()).limit(1))


def exposure(db, service_id):
    """What was already delivered to this provider: counts, dates and sizes from the receipts."""
    rows = db.execute(select(Task.id, Task.resource_id, Task.classification, Task.delivered_at, Task.fallback,
                             Receipt.byte_count, Receipt.input_sha256, Receipt.received_at)
                      .join(Receipt, Receipt.request_id == Task.id)
                      .where(Task.provider_id == service_id, Task.status == "DELIVERED")
                      .order_by(Task.delivered_at)).all()
    titles = {}
    for row in rows:
        if row.resource_id not in titles:
            resource = db.get(LiveResource, row.resource_id)
            titles[row.resource_id] = (resource.title if resource else None) or row.resource_id
    times = [_aware(row.delivered_at or row.received_at) for row in rows if (row.delivered_at or row.received_at)]
    return {"tasks": len(rows), "confidential": sum(row.classification == "CONFIDENTIAL" for row in rows),
            "redacted": sum(row.fallback == "REDACTED" for row in rows),
            "bytes": sum(row.byte_count or 0 for row in rows),
            "first": _iso(min(times)) if times else None, "last": _iso(max(times)) if times else None,
            "documents": list(titles.values())[:20], "document_count": len(titles), "rows": rows}


def volume(db, service_id, days=7):
    since = now() - timedelta(days=days)
    counts = dict(db.execute(select(Task.classification, func.count()).where(Task.provider_id == service_id,
                                                                             Task.created_at >= since)
                             .group_by(Task.classification)).all())
    held = db.scalar(select(func.count()).select_from(Task).where(Task.provider_id == service_id,
                                                                  Task.status == "WAITING_POLICY")) or 0
    confidential = counts.get("CONFIDENTIAL", 0)
    return {"days": days, "confidential": confidential, "public": counts.get("PUBLIC", 0),
            "confidential_per_day": round(confidential / days, 1), "held_now": held}


def workflows_for(db, registry, service_id):
    """Workflows that send confidential work to this provider, with their hold limits and alternatives."""
    from .tasks import evaluate
    actors = {actor.id: actor for actor in registry.actors}
    result = []
    for workflow in registry.workflows:
        if workflow.provider != service_id:
            continue
        documents = [db.get(LiveResource, rid) for rid in workflow.resources]
        confidential = [doc for doc in documents if doc is not None and doc.classification == "CONFIDENTIAL"]
        if not confidential:
            continue
        alternatives = []
        for alternative in workflow.alternatives:
            service = db.get(Service, alternative)
            decision, _ = evaluate(db, registry, provider_id=alternative, resource=confidential[0])
            alternatives.append({"id": alternative, "name": service.name if service else alternative,
                                 "ready": decision.decision == "ALLOW", "reason": decision.reason})
        actor = actors.get(workflow.actor)
        result.append({"id": workflow.id, "name": workflow.name, "actor": workflow.actor,
                       "actor_name": actor.name if actor else workflow.actor,
                       "documents": [doc.title or doc.id for doc in confidential][:10], "document_count": len(confidential),
                       "max_hold_minutes": workflow.max_hold_minutes, "when_held_too_long": workflow.when_held_too_long,
                       "alternatives": alternatives})
    return result


def requests_for(db, service_id):
    return list(db.scalars(select(DeletionRequest).where(DeletionRequest.service_id == service_id)
                           .order_by(DeletionRequest.created_at.desc())))


# --------------------------------------------------------------------------- the plan
def plan(db, registry, service_id, *, link=lambda *parts: None, today=None):
    service = db.get(Service, service_id)
    config = registry.provider(service_id)
    if service is None or config is None:
        raise PlanError("No registered provider has that ID", 404)
    today = today or now().date()
    workspace = registry.workspace
    notice = notice_for(db, service_id, today)
    preview = (notice.preview or {}) if notice else {}
    readable = preview.get("status") == "OK"
    effective = notice.effective_date if notice else None
    traffic = volume(db, service_id)
    sent = exposure(db, service_id)
    workflows = workflows_for(db, registry, service_id)
    requests = requests_for(db, service_id)
    holding = traffic["held_now"] > 0

    if notice and readable:
        outcome = preview.get("outcome")
    elif notice:
        outcome = "UNKNOWN"
    else:
        outcome = "HOLDING_NOW" if holding else "NO_CHANGE_ANNOUNCED"
    phase = "BEFORE" if effective and effective >= today else ("AFTER" if notice or holding else None)
    problems = preview.get("problems") or []
    held_reasons = set(db.scalars(select(Task.reason).where(Task.provider_id == service_id,
                                                            Task.status == "WAITING_POLICY").distinct()))
    training_problem = any(item.get("dimension") == "training" for item in problems) or any(
        (reason or "").upper().startswith("TRAINING") for reason in held_reasons)
    retroactive = preview.get("retroactive")
    review_by = effective - timedelta(days=workspace.review_lead_days) if effective else None

    actions = []

    def add(key, title, detail, status, href=None):
        actions.append({"id": key, "title": title, "detail": detail, "status": status, "link": href})

    if notice:
        if readable:
            changed = ", ".join(item["topic"] for item in preview.get("changed") or []) or "no topic Privora checks"
            add("read", "Read what changes",
                f"Privora read the new terms at {preview.get('url')}. Changed: {changed}. "
                + ("They would still meet your rule." if outcome == "WOULD_MEET_RULE"
                   else "They would not meet your rule, so confidential work would wait."), "DONE", link("services", service_id))
        else:
            why = ("the email didn't link the new terms on the provider's own site" if not preview
                   else f"the linked page couldn't be read ({preview.get('status')})")
            add("read", "Read the new terms yourself",
                f"Privora couldn't preview them: {why}. Until they take effect, Privora keeps deciding on the current terms.",
                "TODO", link("services", service_id))
    if training_problem:
        where = (f"Use {service.name}'s own setting: {config.opt_out_url}" if config.opt_out_url
                 else f"No opt-out page is recorded for {service.name}; add opt_out_url to its entry in the workspace file once you find it.")
        add("opt_out", "Turn off training on your account",
            f"{where} Then approve the new version in Review with proof of the setting (a screenshot or the provider's "
            "confirmation), so the approval rests on evidence.", "TODO", config.opt_out_url or None)
    if workflows and (outcome in ("WOULD_HOLD", "UNKNOWN", "HOLDING_NOW")):
        missing = [item["name"] for item in workflows if not any(alt["ready"] for alt in item["alternatives"])]
        if missing:
            add("alternatives", "Line up an approved alternative",
                f"No approved alternative is ready for: {', '.join(missing)}. List one under `alternatives` for each "
                "workflow in the workspace file; it is checked against your rule like any provider.", "TODO")
        elif not workspace.reroute:
            add("alternatives", "Turn on rerouting",
                "Every affected workflow has an approved alternative, but `reroute` is off in the workspace file, so "
                "held work would only wait.", "TODO")
        else:
            add("alternatives", "Alternatives ready", "Held work moves to an approved alternative automatically.", "DONE")
        unlimited = [item["name"] for item in workflows if not item["max_hold_minutes"]]
        add("hold_limit", "Decide how long work may wait" if unlimited else "Hold limits set",
            (f"No hold limit for: {', '.join(unlimited)}. Set max_hold_minutes and when_held_too_long (escalate, cancel "
             "or redact) so held work doesn't wait forever.") if unlimited
            else "Each affected workflow escalates, stops or sends a redacted copy after its limit.",
            "TODO" if unlimited else "DONE")
        if not workspace.business_hours:
            add("hours", "Set business hours",
                "Without business hours, held work can expire overnight before anyone sees it. Set business_hours and "
                "timezone in the workspace file.", "TODO")
        people = sorted({item["actor_name"] for item in workflows})
        add("people", "Tell the people whose work will wait",
            f"{', '.join(people)}: {traffic['confidential']} confidential requests to {service.name} in the last "
            f"{traffic['days']} days (about {traffic['confidential_per_day']:g} a day).", "INFO")
    if sent["tasks"] and (problems or holding or retroactive or outcome == "UNKNOWN"):
        latest = requests[0] if requests else None
        status = ("DONE" if latest and latest.status in ("SENT", "CONFIRMED") else
                  "IN_PROGRESS" if latest and latest.status == "DRAFT" else "TODO")
        add("delete", f"Ask {service.name} to delete what was already sent",
            f"{sent['tasks']} requests reached {service.name} between {sent['first'][:10]} and {sent['last'][:10]} "
            f"({_size(sent['bytes'])})." + (" The new terms say they also cover content sent before; see the quote."
                                             if retroactive else ""), status)
    if review_by:
        add("deadline", f"Decide by {review_by.isoformat()}",
            f"The new terms take effect on {effective.isoformat()}. The review deadline is {workspace.review_lead_days} "
            "days before, and it's in the calendar feed.", "INFO")

    return {
        "service": {"id": service.id, "name": service.name, "status": service.status, "category": config.category,
                    "privacy_contact": config.privacy_contact or None, "opt_out_url": config.opt_out_url or None},
        "phase": phase, "outcome": outcome,
        "effective_date": effective.isoformat() if effective else None,
        "days_until": (effective - today).days if effective else None,
        "review_by": review_by.isoformat() if review_by else None,
        "notice": ({"id": notice.id, "subject": notice.subject, "received_at": _iso(notice.received_at),
                    "effective_quote": notice.effective_quote, "sender_domain": notice.sender_domain} if notice else None),
        "preview": ({"status": preview.get("status"), "url": preview.get("url"), "outcome": preview.get("outcome"),
                     "changed": preview.get("changed") or [], "problems": problems,
                     "sender_verified": bool(preview.get("sender_verified"))} if preview else None),
        "retroactive": retroactive,
        "traffic": traffic,
        "already_sent": {key: value for key, value in sent.items() if key != "rows"},
        "workflows": workflows,
        "continuity": {"business_hours": workspace.business_hours, "timezone": workspace.timezone,
                       "reroute": workspace.reroute, "redacted_fallback": workspace.redacted_fallback},
        "actions": actions,
        "open_actions": sum(item["status"] in ("TODO", "IN_PROGRESS") for item in actions),
        "deletion_requests": [request_view(row) for row in requests],
        "link": link("transitions", service_id),
    }


def overview(db, registry, *, link=lambda *parts: None, today=None):
    """Every provider with a change ahead (or just past), held work now, or an open deletion request."""
    from .notices import VendorNotice
    today = today or now().date()
    ids = set(db.scalars(select(VendorNotice.service_id).where(
        VendorNotice.service_id.is_not(None), VendorNotice.effective_date >= today - timedelta(days=RECENT_DAYS))))
    ids |= set(db.scalars(select(Task.provider_id).where(Task.status == "WAITING_POLICY").distinct()))
    ids |= set(db.scalars(select(DeletionRequest.service_id).where(DeletionRequest.status.in_(("DRAFT", "SENT")))))
    items = []
    for service_id in sorted(item for item in ids if registry.provider(item) is not None):
        full = plan(db, registry, service_id, link=link, today=today)
        items.append({key: full[key] for key in ("service", "phase", "outcome", "effective_date", "days_until",
                                                  "review_by", "open_actions", "link")}
                     | {"held_now": full["traffic"]["held_now"], "retroactive": bool(full["retroactive"]),
                        "deletion": full["deletion_requests"][0]["status"] if full["deletion_requests"] else None})
    items.sort(key=lambda item: (item["days_until"] is None, item["days_until"] if item["days_until"] is not None else 0,
                                 item["service"]["name"]))
    return items


# --------------------------------------------------------------------------- deletion requests
def request_view(row):
    return {"id": row.id, "service_id": row.service_id, "status": row.status, "created_at": _iso(row.created_at),
            "created_by": row.created_by, "recipient": row.recipient, "subject": row.subject, "body": row.body,
            "task_count": row.task_count, "byte_count": row.byte_count, "first_sent_at": _iso(row.first_sent_at),
            "last_sent_at": _iso(row.last_sent_at), "sent_at": _iso(row.sent_at),
            "follow_up_on": row.follow_up_on.isoformat() if row.follow_up_on else None,
            "closed_at": _iso(row.closed_at), "note": row.note}


def draft_deletion(db, registry, service_id, *, created_by, effective=None):
    """Write a deletion request from the receipts. Stored as a draft; a person sends it."""
    service = db.get(Service, service_id)
    config = registry.provider(service_id)
    if service is None or config is None:
        raise PlanError("No registered provider has that ID", 404)
    sent = exposure(db, service_id)
    if not sent["tasks"]:
        raise PlanError(f"Nothing has been delivered to {service.name}, so there is nothing to ask it to delete", 409)
    if db.scalar(select(DeletionRequest).where(DeletionRequest.service_id == service_id,
                                               DeletionRequest.status == "DRAFT")) is not None:
        raise PlanError("A draft for this provider already exists; edit or withdraw it first", 409)
    organisation = registry.workspace.name
    workflows = sorted({workflow.name for workflow in registry.workflows if workflow.provider == service_id})
    rows = sent["rows"]
    first, last = sent["first"][:10], sent["last"][:10]
    subject = f"Request to delete data submitted by {organisation} ({sent['tasks']} requests, {first} to {last})"
    lines = [
        f"Hello {service.name} privacy team,",
        "",
        f"{organisation} uses {service.name}" + (f" for {', '.join(workflows)}" if workflows else "") + ". "
        + (f"Your terms change on {effective.isoformat()}, and we" if effective else "We")
        + " are asking you to delete the content we submitted to your service, and any copies, including from "
          "training datasets, logs and backups where that is possible.",
        "",
        f"What we submitted: {sent['tasks']} requests between {first} and {last} ({_size(sent['bytes'])} in total). "
        "The request IDs, times and SHA-256 fingerprints of what we sent are listed below so you can find them. "
        "The list contains no content.",
        "",
        "Please confirm the deletion, or tell us what can't be deleted and why, within 30 days. Where the GDPR or a "
        "similar law applies, this is also a request under its right to erasure (GDPR Article 17).",
        "",
        "Request ID | sent at (UTC) | bytes | SHA-256",
    ]
    for row in rows[:MAX_LISTED]:
        at = _aware(row.delivered_at or row.received_at)
        lines.append(f"{row.id} | {at.strftime('%Y-%m-%d %H:%M') if at else '-'} | {row.byte_count or 0} | {row.input_sha256 or '-'}")
    if len(rows) > MAX_LISTED:
        lines.append(f"... and {len(rows) - MAX_LISTED} more; we can send the full list on request.")
    lines += ["", "Thank you,", organisation]
    times = [_aware(row.delivered_at or row.received_at) for row in rows if (row.delivered_at or row.received_at)]
    record = DeletionRequest(id=str(uuid.uuid4()), service_id=service_id, created_by=created_by[:80], status="DRAFT",
                             recipient=config.privacy_contact or None, subject=subject[:300], body="\n".join(lines),
                             task_count=sent["tasks"], byte_count=sent["bytes"], task_ids=[row.id for row in rows],
                             first_sent_at=min(times) if times else None, last_sent_at=max(times) if times else None)
    db.add(record)
    db.flush()
    return record


def update_deletion(db, request_id, *, status=None, recipient=None, body=None, note=None, at=None):
    row = db.get(DeletionRequest, request_id)
    if row is None:
        raise PlanError("No deletion request has that ID", 404)
    at = at or now()
    if recipient is not None or body is not None:
        if row.status != "DRAFT":
            raise PlanError("Only a draft can be edited", 409)
        if recipient is not None:
            row.recipient = " ".join(recipient.split())[:200] or None
        if body is not None:
            if not body.strip():
                raise PlanError("The request needs some text")
            row.body = body[:50_000]
    if note is not None:
        row.note = " ".join(note.split())[:500] or None
    if status is not None and status != row.status:
        if status not in MOVES.get(row.status, set()):
            raise PlanError(f"A {row.status.lower()} request can't become {status.lower()}", 409)
        row.status = status
        if status == "SENT":
            row.sent_at = at
            row.follow_up_on = (at + timedelta(days=FOLLOW_UP_DAYS)).date()
        else:
            row.closed_at = at
    return row


def open_requests(db):
    return list(db.scalars(select(DeletionRequest).order_by(DeletionRequest.created_at.desc()).limit(200)))

