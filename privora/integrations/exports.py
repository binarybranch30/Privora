"""I10 · Compliance and observability exports.

`evidence_pack` builds one zip for an auditor (SOC 2 / ISO 27001 style evidence): rule versions, approvals with the
reviewer's written evidence, every policy version with its digests and readings, observed changes, the audit CSV,
the project's verification notes, a manifest with SHA-256 of every file and an INDEX.md explaining each item.
Policy texts are referenced by digest, not copied; documents' contents are never included.

`DecisionLog` follows the persisted task events (the decisions) and writes each as a JSON line and/or an
OpenTelemetry log record over OTLP/HTTP JSON. It reads the database, so it needs nothing from the event hub.
"""
import asyncio
import hashlib
import io
import json
import logging
import os
import zipfile
from datetime import timezone
from pathlib import Path

import httpx
from sqlalchemy import func, select

from ..db import Change, Service, Version, now
from ..live_models import LiveReview
from ..models import PolicyClaim, Task, TaskEvent

LOG = logging.getLogger(__name__)
VERIFICATION = Path(__file__).resolve().parents[2] / "docs" / "VERIFICATION.md"
BATCH = 500


def iso(value):
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def dumps(value):
    return (json.dumps(value, ensure_ascii=False, indent=1, default=str) + "\n").encode("utf-8")


INDEX = """# Privora evidence pack · {workspace}

Generated {generated} by Privora for workspace `{workspace}` ({name}). Every file is listed in `manifest.json` with its
size and SHA-256, so the pack can be checked after it is handed over.

| File | What it shows |
| --- | --- |
| `rules.json` | Every version of the organization's rule ({rules} versions). Versions never change once created; each has its reason and whether it came from the registry file or the dashboard. Every decision records the rule version it was made under. |
| `approvals.json` | Every approval and withdrawal of a provider's terms ({reviews} records): the provider, the exact version, the reviewer's written evidence, when, and that version's text digest (`digest`) and meaning digest (`claims_digest`). |
| `policy_versions.json` | Every version of each watched provider's published terms ({versions} versions): when it was read, from where, the SHA-256 of the text (`digest`), the meaning digest, how it was authorized (`ADMIN_REVIEW`, `AUTO`, `CARRIED_FORWARD`, `REVOKED` or not at all), and the readings with the exact sentence each came from. The texts themselves are not copied; the digest identifies them. |
| `policy_changes.json` | Every observed change ({changes} changes): which readings changed, relevance, and the effect on enforcement. |
| `audit.csv` | One row per task ({tasks} tasks, newest first, at most 10,000): who sent which registered document to which provider, under which terms and rule version, and the decision. Same columns as the dashboard's audit export. Document contents are never part of it. {truncated} |
| `VERIFICATION.md` | The project's record of which checks were actually run and what they showed. {verification} |
| `manifest.json` | File sizes and SHA-256 digests for everything above. |

How decisions are made: deterministic rule evaluation over the readings of the provider's published terms. No
language model takes part, and an approval is tied to one exact version of the terms.
"""


async def evidence_pack(ctx):
    """(filename, zip bytes)."""
    generated = now()
    endpoints, workspace = ctx.endpoints, ctx.registry.workspace
    rules = await endpoints.get("/api/rules")
    with ctx.db_factory() as db:
        names = {row.id: row.name for row in db.scalars(select(Service))}
        versions = {(row.service_id, row.number): row for row in db.scalars(select(Version))}
        reviews = []
        for review in db.scalars(select(LiveReview).order_by(LiveReview.id)):
            version = versions.get((review.service_id, review.version))
            reviews.append({"id": review.id, "service_id": review.service_id, "service": names.get(review.service_id),
                            "version": review.version, "action": "REVOKED" if review.applicability == "REVOKED" else "APPROVED",
                            "evidence": review.agreement, "at": iso(review.reviewed_at),
                            "digest": version.digest if version else None, "claims_digest": version.claims_digest if version else None})
        claims = {}
        for claim in db.scalars(select(PolicyClaim).order_by(PolicyClaim.id)):
            claims.setdefault(claim.version_id, []).append({"topic": claim.dimension, "value": claim.value, "status": claim.status,
                                                            "quote": claim.quote})
        services = {}
        for (service_id, _), version in sorted(versions.items()):
            services.setdefault(service_id, {"service_id": service_id, "service": names.get(service_id), "versions": []})["versions"].append({
                "number": version.number, "observed_at": iso(version.observed_at), "source": version.source,
                "digest": version.digest, "claims_digest": version.claims_digest, "authorized_by": version.authorized_by,
                "authorized_at": iso(version.authorized_at), "readings": claims.get(version.id, [])})
        changes = [{"id": change.id, "service_id": change.service_id, "service": names.get(change.service_id),
                    "observed_at": iso(change.observed_at),
                    "version": getattr(db.get(Version, change.version_id), "number", None),
                    "previous_version": getattr(db.get(Version, change.previous_id), "number", None) if change.previous_id else None,
                    "relevance": change.relevance, "enforcement": change.enforcement, "reason": change.reason,
                    "carried_forward": change.carried_forward, "rule": change.rule, "readings_changed": change.clauses}
                   for change in db.scalars(select(Change).order_by(Change.id))]
        task_count = db.scalar(select(func.count()).select_from(Task)) or 0
    export = await endpoints.get("/api/audit/export", format="csv")
    truncated = export.headers.get("x-privora-export-truncated") == "true"
    verification = VERIFICATION.read_bytes() if VERIFICATION.is_file() else None
    files = {
        "rules.json": dumps({"workspace": workspace.id, "rule_id": ctx.registry.rule.id, "versions": rules}),
        "approvals.json": dumps({"workspace": workspace.id, "reviews": reviews}),
        "policy_versions.json": dumps({"workspace": workspace.id, "services": list(services.values())}),
        "policy_changes.json": dumps({"workspace": workspace.id, "changes": changes}),
        "audit.csv": bytes(export.body),
    }
    if verification is not None:
        files["VERIFICATION.md"] = verification
    files = {"INDEX.md": INDEX.format(
        workspace=workspace.id, name=workspace.name, generated=iso(generated), rules=len(rules), reviews=len(reviews),
        versions=len(versions), changes=len(changes), tasks=task_count,
        truncated="This export was truncated to the newest 10,000 tasks." if truncated else "",
        verification="" if verification is not None else "(Not found on this machine; not included.)").encode("utf-8"), **files}
    manifest = {"workspace": workspace.id, "generated_at": iso(generated),
                "files": [{"name": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()} for name, data in files.items()]}
    files["manifest.json"] = dumps(manifest)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            info = zipfile.ZipInfo(f"privora-evidence-{workspace.id}/{name}", date_time=generated.timetuple()[:6])
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    return f"privora-{workspace.id}-evidence-{generated.date().isoformat()}.zip", buffer.getvalue()


# ------------------------------------------------------------------ decision logs
def decision_records(db, after, limit=BATCH):
    rows = db.execute(select(TaskEvent, Task).join(Task, Task.id == TaskEvent.task_id)
                      .where(TaskEvent.id > after).order_by(TaskEvent.id).limit(limit)).all()
    records = []
    for event, task in rows:
        failed = [step.get("check") for step in (event.trace or []) if step.get("result") in {"FAIL", "AMBIGUOUS", "MISSING"}]
        records.append({"time": iso(event.at), "event_id": event.id, "task_id": task.id, "status": event.status,
                        "decision": event.decision, "reason": event.reason, "workspace": None,
                        "actor_id": task.actor_id, "workflow_id": task.workflow_id, "resource_id": task.resource_id,
                        "classification": task.classification, "provider_id": task.provider_id,
                        "policy_change_id": event.policy_change_id, "policy_version": event.policy_version,
                        "rule_version": event.rule_version, "failed_checks": failed})
    return records


SEVERITY = {"BLOCKED": (13, "WARN"), "WAITING_POLICY": (13, "WARN"), "FAILED": (17, "ERROR"), "INTERRUPTED": (17, "ERROR")}


def otlp_payload(records, workspace):
    def value(item):
        if isinstance(item, bool):
            return {"boolValue": item}
        if isinstance(item, int):
            return {"intValue": str(item)}
        if isinstance(item, list):
            return {"arrayValue": {"values": [value(part) for part in item]}}
        return {"stringValue": str(item)}

    logs = []
    for record in records:
        number, text = SEVERITY.get(record["status"], (9, "INFO"))
        stamp = int(_parse(record["time"]).timestamp() * 1_000_000_000)
        logs.append({"timeUnixNano": str(stamp), "observedTimeUnixNano": str(stamp), "severityNumber": number, "severityText": text,
                     "body": {"stringValue": f"privora decision {record['status']} {record['reason'] or ''}".strip()},
                     "attributes": [{"key": f"privora.{key}", "value": value(item)} for key, item in record.items()
                                    if item is not None and key not in {"time"}]})
    return {"resourceLogs": [{"resource": {"attributes": [
        {"key": "service.name", "value": {"stringValue": "privora"}},
        {"key": "privora.workspace", "value": {"stringValue": workspace}}]},
        "scopeLogs": [{"scope": {"name": "privora.decisions"}, "logRecords": logs}]}]}


def _parse(text):
    from datetime import datetime
    return datetime.fromisoformat(text)


class DecisionLog:
    def __init__(self, ctx, *, transport=None, interval=2.0):
        self.ctx, self.transport, self.interval = ctx, transport, interval
        settings = ctx.settings
        self.path = Path(settings.decision_log) if settings.decision_log else None
        self.endpoint = settings.otlp_endpoint or None
        self.file_cursor = self.otlp_cursor = None
        self.exported = {"file": 0, "otlp": 0}
        self.last_error = None

    @property
    def enabled(self):
        return bool(self.path or self.endpoint)

    def start(self):
        """File: resume after the last line written (a sidecar cursor). OTLP: start from now, never replay history."""
        with self.ctx.db_factory() as db:
            latest = db.scalar(select(func.max(TaskEvent.id))) or 0
        if self.path:
            cursor_file = self.path.with_name(self.path.name + ".cursor")
            try:
                self.file_cursor = int(cursor_file.read_text().strip())
            except (OSError, ValueError):
                self.file_cursor = 0
        if self.endpoint:
            self.otlp_cursor = latest

    def write_file(self, records):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as out:
            for record in records:
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
            out.flush()
            os.fsync(out.fileno())
        cursor_file = self.path.with_name(self.path.name + ".cursor")
        temporary = cursor_file.with_name(cursor_file.name + ".part")
        temporary.write_text(str(records[-1]["event_id"]))
        os.replace(temporary, cursor_file)

    async def export_once(self):
        workspace = self.ctx.registry.workspace.id
        if self.path is not None:
            with self.ctx.db_factory() as db:
                records = decision_records(db, self.file_cursor)
            if records:
                for record in records:
                    record["workspace"] = workspace
                await asyncio.to_thread(self.write_file, records)
                self.file_cursor = records[-1]["event_id"]
                self.exported["file"] += len(records)
        if self.endpoint is not None:
            with self.ctx.db_factory() as db:
                records = decision_records(db, self.otlp_cursor)
            if records:
                for record in records:
                    record["workspace"] = workspace
                try:
                    async with httpx.AsyncClient(timeout=5, transport=self.transport) as client:
                        response = await client.post(self.endpoint, json=otlp_payload(records, workspace))
                    if response.status_code >= 400:
                        raise ConnectionError(f"HTTP {response.status_code}")
                except (httpx.HTTPError, ConnectionError) as error:
                    self.last_error = f"OTLP export failed ({type(error).__name__}: {error})"[:200]
                    LOG.warning(self.last_error)
                    return  # the cursor stays: the same records are sent again next time
                self.otlp_cursor = records[-1]["event_id"]
                self.exported["otlp"] += len(records)
                self.last_error = None

    async def run(self):
        self.start()
        while True:
            try:
                await self.export_once()
            except Exception as error:  # noqa: BLE001 - logging must never stop the instance
                self.last_error = f"Decision log failed ({type(error).__name__})"
                LOG.warning(self.last_error)
            await asyncio.sleep(self.interval)

    def status(self):
        return {"file": str(self.path) if self.path else None, "otlp_endpoint": self.endpoint, "exported": self.exported,
                "last_error": self.last_error}
