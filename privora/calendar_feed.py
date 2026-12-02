"""Calendar feed (iCalendar, RFC 5545) for upcoming terms changes and deletion-request follow-ups.

Events, all-day, from what Privora already stores:

- "<Provider>'s new terms take effect" on the effective date of the newest notice per provider and date;
- "Review <Provider>'s new terms" on the review deadline (`workspace.review_lead_days` before);
- "Follow up: deletion request to <Provider>" 30 days after a request was marked sent, until it is closed.

Every event has a stable UID, so a calendar that subscribes updates in place rather than duplicating. The feed
carries provider names, dates and dashboard links only: no terms text, no document names, no counts of anyone's
work beyond the number of affected workflows.

Two ways to read it: `GET /api/calendar.ics` for a signed-in administrator (download and import), and, only when
`LIVE_CALENDAR_TOKEN` is set (proposed, awaiting approval), `GET /api/calendar/feed.ics?key=...` for a calendar
app to subscribe to. Calendar apps can't send headers, so that key is in the address: treat the address as a
secret, and rotate the token to revoke it.
"""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select

from .db import Service, now
from .planning import DeletionRequest

PRODID = "-//Privora//Upcoming terms changes//EN"


def escape(text):
    return (str(text).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n"))


def fold(line):
    """Lines longer than 75 octets continue on the next line after a space (RFC 5545 section 3.1)."""
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    parts, current = [], b""
    for char in line:
        encoded = char.encode("utf-8")
        if len(current) + len(encoded) > (75 if not parts else 74):
            parts.append(current.decode("utf-8"))
            current = b""
        current += encoded
    parts.append(current.decode("utf-8"))
    return "\r\n ".join(parts)


def event(uid, day, summary, description, url, stamp):
    lines = ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{stamp}", f"DTSTART;VALUE=DATE:{day.strftime('%Y%m%d')}",
             f"DTEND;VALUE=DATE:{(day + timedelta(days=1)).strftime('%Y%m%d')}", f"SUMMARY:{escape(summary)}",
             f"DESCRIPTION:{escape(description)}", "TRANSP:TRANSPARENT"]
    if url:
        lines.append(f"URL:{url}")
    lines.append("END:VEVENT")
    return lines


def entries(db, registry, upcoming, *, link=lambda *parts: None, today=None):
    """The feed's events as dicts (also what the dashboard shows as a list)."""
    today = today or now().date()
    lead = registry.workspace.review_lead_days
    items = []
    for notice in upcoming:      # NoticeInbox.upcoming(): newest notice per provider and date
        service = notice.get("service") or {}
        if not service.get("id") or not notice.get("effective_date"):
            continue
        effective = date.fromisoformat(notice["effective_date"])
        affected = len(notice.get("affected") or [])
        outcome = notice.get("outcome")
        notice_id = notice["notice_id"]
        verdict = ("They would still meet your rule." if outcome == "WOULD_MEET_RULE"
                   else f"They would not meet your rule: confidential work in {affected} workflow"
                        f"{'s' if affected != 1 else ''} would wait." if outcome == "WOULD_HOLD"
                   else "Privora couldn't preview the new terms; read them yourself.")
        plan_link = link("transitions", service["id"])
        items.append({"uid": f"effective-{notice_id}@privora", "date": effective, "kind": "EFFECTIVE",
                      "service": service, "summary": f"{service['name']}'s new terms take effect",
                      "description": f"{verdict} Transition plan: {plan_link or 'the Transitions page in Privora'}",
                      "url": plan_link})
        deadline = effective - timedelta(days=lead)
        items.append({"uid": f"review-{notice_id}@privora", "date": deadline, "kind": "REVIEW_DEADLINE",
                      "service": service, "summary": f"Review {service['name']}'s new terms",
                      "description": f"Decision deadline: {lead} days before the new terms take effect on "
                                     f"{effective.isoformat()}. {verdict}",
                      "url": plan_link})
    for row in db.scalars(select(DeletionRequest).where(DeletionRequest.status == "SENT",
                                                        DeletionRequest.follow_up_on.is_not(None))):
        service = db.get(Service, row.service_id)
        name = service.name if service else row.service_id
        items.append({"uid": f"deletion-{row.id}@privora", "date": row.follow_up_on, "kind": "DELETION_FOLLOW_UP",
                      "service": {"id": row.service_id, "name": name},
                      "summary": f"Follow up: deletion request to {name}",
                      "description": f"Sent on {row.sent_at.date().isoformat() if row.sent_at else 'unknown'}; no "
                                     "confirmation recorded yet. Mark it confirmed or refused in Privora.",
                      "url": link("transitions", row.service_id)})
    items.sort(key=lambda item: (item["date"], item["summary"]))
    for item in items:
        item["days_until"] = (item["date"] - today).days
    return items


def render(items, *, calendar_name):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:{PRODID}", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
             f"X-WR-CALNAME:{escape(calendar_name)}", "X-PUBLISHED-TTL:PT1H", "REFRESH-INTERVAL;VALUE=DURATION:PT1H"]
    for item in items:
        lines += event(item["uid"], item["date"], item["summary"], item["description"], item["url"], stamp)
    lines.append("END:VCALENDAR")
    return "\r\n".join(fold(line) for line in lines) + "\r\n"
