"""Keep work moving when terms change at a bad time (proposed, awaiting approval).

Three pieces, all driven by the trusted workspace file:

- Business hours (`workspace.business_hours`). Held work never expires outside them: its expiry moves to the
  next opening plus `morning_grace_minutes`, so a change at 2 a.m. doesn't quietly kill work before anyone wakes.
  At each opening, a briefing of what is waiting is published (`work.briefing`).
- A hold limit per workflow (`max_hold_minutes`, `when_held_too_long`): escalate, cancel cleanly, or send a
  redacted copy. The redacted copy is the only one that sends anything, and only when the workspace allows it,
  the provider passes the rule for public data, and the redaction found nothing it was unsure about.
- `held_since`: when the current wait began, from the task's own event history.

Nothing here decides whether a transfer is authorized: that stays with the engine.
"""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from .db import Service, now
from .models import Task, TaskEvent
from .sanitize import assess

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
# A redacted fallback replaces everything the detector finds and never sends a credential at all.
FALLBACK_RULES = {"credential": "block", "financial": "redact", "personal": "redact", "confidential": "redact",
                  "infrastructure": "redact"}
# Events after which a new wait begins.
WAIT_STARTS = ("QUEUED", "RESUMED", "REROUTED", "FALLBACK")
BRIEFING_WINDOW = timedelta(hours=2)


def parse_days(spec):
    """'mon-fri', 'mon,wed,fri' or 'mon-fri,sun' → a set of weekday numbers (Monday is 0)."""
    days = set()
    for part in [item.strip().lower() for item in (spec or "").split(",") if item.strip()]:
        if "-" in part:
            first, last = (item.strip() for item in part.split("-", 1))
            if first not in DAYS or last not in DAYS:
                raise ValueError(f"Unknown day in business_days: {part!r}")
            start, end = DAYS.index(first), DAYS.index(last)
            days.update(range(start, end + 1) if start <= end else [*range(start, 7), *range(0, end + 1)])
        elif part in DAYS:
            days.add(DAYS.index(part))
        else:
            raise ValueError(f"Unknown day in business_days: {part!r}")
    if not days:
        raise ValueError("business_days needs at least one day, for example mon-fri")
    return frozenset(days)


class BusinessHours:
    def __init__(self, workspace):
        self.enabled = bool(workspace.business_hours)
        self.zone = ZoneInfo(workspace.timezone)
        self.grace = timedelta(minutes=workspace.morning_grace_minutes)
        self.days = parse_days(workspace.business_days)
        if self.enabled:
            start, end = workspace.business_hours.split("-")
            self.start, self.end = time.fromisoformat(start), time.fromisoformat(end)

    def _local(self, at):
        return at.astimezone(self.zone)

    def opening(self, day):
        return datetime.combine(day, self.start, self.zone)

    def is_open(self, at):
        if not self.enabled:
            return True
        local = self._local(at)
        return local.weekday() in self.days and self.start <= local.time() < self.end

    def next_open(self, at):
        """The next opening at or after `at` (an aware datetime)."""
        local = self._local(at)
        for offset in range(0, 8):
            day = local.date() + timedelta(days=offset)
            if day.weekday() in self.days:
                candidate = self.opening(day)
                if candidate >= local:
                    return candidate
        return self.opening(local.date() + timedelta(days=8))      # unreachable with at least one business day

    def opened_today(self, at):
        """Today's opening if today is a business day and it has passed, else None."""
        local = self._local(at)
        if local.weekday() not in self.days:
            return None
        opening = self.opening(local.date())
        return opening if opening <= local else None

    def describe(self, workspace):
        if not self.enabled:
            return None
        return {"hours": workspace.business_hours, "days": workspace.business_days, "timezone": workspace.timezone,
                "morning_grace_minutes": workspace.morning_grace_minutes}


def held_since(db, task):
    """When the task's current wait began: its first WAITING_POLICY event after the last time it was queued."""
    restarted = db.scalar(select(func.max(TaskEvent.id)).where(TaskEvent.task_id == task.id,
                                                               TaskEvent.status.in_(WAIT_STARTS)))
    query = select(func.min(TaskEvent.at)).where(TaskEvent.task_id == task.id,
                                                 TaskEvent.status.in_(("WAITING_POLICY", "FALLBACK_REFUSED")))
    if restarted is not None:
        query = query.where(TaskEvent.id > restarted)
    return db.scalar(query)


def has_event(db, task, status):
    return db.scalar(select(func.count()).select_from(TaskEvent).where(TaskEvent.task_id == task.id,
                                                                       TaskEvent.status == status)) > 0


def redact_for_fallback(text):
    """(ok, redacted text, summary). ok is False when anything needs a person (a guess such as a name, or a
    category the fallback never sends), so nothing is sent; the summary carries counts only, never values."""
    result = assess(text, rules=FALLBACK_RULES)
    summary = {"decision": result.decision, "replaced": len(result.transformations),
               "by_category": {name: count for name, count in result.summary["by_category"].items() if count}}
    return result.decision in ("SANITISE", "ALLOW"), result.sanitised, summary


def briefing(db, registry, since):
    """What is waiting at the opening, and what happened to held work since `since`. Counts and names only."""
    held = db.execute(select(Task.provider_id, func.count()).where(Task.status == "WAITING_POLICY")
                      .group_by(Task.provider_id)).all()
    oldest = db.scalar(select(func.min(Task.created_at)).where(Task.status == "WAITING_POLICY"))
    overnight = dict(db.execute(select(TaskEvent.status, func.count(func.distinct(TaskEvent.task_id)))
                                .where(TaskEvent.at >= since,
                                       TaskEvent.status.in_(("HOLD_EXTENDED", "OVERDUE", "FALLBACK", "EXPIRED", "RESUMED")))
                                .group_by(TaskEvent.status)).all())
    providers = [{"id": provider_id, "name": getattr(db.get(Service, provider_id), "name", provider_id), "held": count}
                 for provider_id, count in sorted(held, key=lambda row: -row[1])]
    total = sum(item["held"] for item in providers)
    return {"held": total, "providers": providers[:20], "oldest_since": oldest.isoformat() if oldest else None,
            "kept_overnight": overnight.get("HOLD_EXTENDED", 0), "overdue": overnight.get("OVERDUE", 0),
            "sent_redacted": overnight.get("FALLBACK", 0), "expired": overnight.get("EXPIRED", 0),
            "released": overnight.get("RESUMED", 0), "since": since.isoformat()}


def briefing_text(summary, workspace_name):
    if not summary["held"]:
        return f"Good morning. Nothing is waiting in {workspace_name}."
    names = ", ".join(f"{item['name']} ({item['held']})" for item in summary["providers"][:5])
    parts = [f"Good morning. {summary['held']} {'task is' if summary['held'] == 1 else 'tasks are'} waiting in "
             f"{workspace_name}: {names}."]
    if summary["kept_overnight"]:
        parts.append(f"{summary['kept_overnight']} would have expired overnight and were kept for you.")
    if summary["overdue"]:
        parts.append(f"{summary['overdue']} passed their hold limit.")
    if summary["sent_redacted"]:
        parts.append(f"{summary['sent_redacted']} were sent as a redacted copy.")
    return " ".join(parts)


def due_briefing(hours, last_day, at=None):
    """The day to brief for, if a briefing is due now (within two hours of today's opening) and not yet sent."""
    at = at or now()
    opening = hours.opened_today(at) if hours.enabled else None
    if opening is None or at - opening > BRIEFING_WINDOW or opening.date() == last_day:
        return None
    return opening
