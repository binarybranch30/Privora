"""I10 · Evidence pack and decision logs (JSON lines and OTLP/HTTP to a local collector), plus the event shim and settings."""
import hashlib
import importlib
import io
import json
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from sqlalchemy import select

from integration_harness import CANARIES, anonymous, held_change, signed_in, stack  # noqa: F401 - fixture
from privora.db import Version
from privora.integrations import config
from privora.integrations.exports import DecisionLog


async def test_evidence_pack_is_complete_checkable_and_free_of_documents(stack):
    build, policies, db_factory = stack
    app = build(auto_authorize=False)
    async with app.router.lifespan_context(app), signed_in(app) as http:
        await app.state.refresh("coder")
        evidence = "Enterprise agreement section 4 excludes our data from training."
        assert (await http.post("/api/services/coder/review", json={"version": 1, "evidence": evidence})).status_code == 200
        await held_change(app, policies)
        response = await http.get("/api/integrations/exports/evidence-pack")
        assert response.status_code == 200 and response.headers["content-type"] == "application/zip"
        assert 'filename="privora-sandbox-evidence-' in response.headers["content-disposition"]
        audit = (await http.get("/api/audit/export?format=csv")).content
        async with anonymous(app) as stranger:
            assert (await stranger.get("/api/integrations/exports/evidence-pack")).status_code == 401

    archive = zipfile.ZipFile(io.BytesIO(response.content))
    files = {name.split("/", 1)[1]: archive.read(name) for name in archive.namelist()}
    assert set(files) == {"INDEX.md", "rules.json", "approvals.json", "policy_versions.json", "policy_changes.json", "audit.csv",
                          "VERIFICATION.md", "manifest.json"}
    index = files["INDEX.md"].decode()
    for name in files:
        if name != "INDEX.md":
            assert f"`{name}`" in index
    manifest = json.loads(files["manifest.json"])
    for item in manifest["files"]:
        assert hashlib.sha256(files[item["name"]]).hexdigest() == item["sha256"] and len(files[item["name"]]) == item["bytes"]

    reviews = json.loads(files["approvals.json"])["reviews"]
    assert reviews[0]["evidence"] == evidence and reviews[0]["version"] == 1 and reviews[0]["action"] == "APPROVED"
    with db_factory() as db:
        digests = {(v.service_id, v.number): v.digest for v in db.scalars(select(Version))}
    assert reviews[0]["digest"] == digests[("coder", 1)]
    versions = {s["service_id"]: s["versions"] for s in json.loads(files["policy_versions.json"])["services"]}
    assert [(v["number"], v["digest"]) for v in versions["coder"]] == [(1, digests[("coder", 1)]), (2, digests[("coder", 2)])]
    assert any(r["topic"] == "training" and "train" in r["quote"] for r in versions["coder"][1]["readings"])
    assert json.loads(files["rules.json"])["versions"][0]["version"] == 1
    assert json.loads(files["policy_changes.json"])["changes"][-1]["previous_version"] == 1
    assert files["audit.csv"] == audit
    for name, data in files.items():
        assert not any(canary.encode() in data for canary in CANARIES), name


class Collector:
    """A local stand-in for an OpenTelemetry collector's OTLP/HTTP logs endpoint."""

    def __init__(self):
        self.batches, self.fail = [], 0
        collector = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = self.rfile.read(int(self.headers["content-length"]))
                if collector.fail:
                    collector.fail -= 1
                    self.send_response(503)
                else:
                    collector.batches.append((self.path, self.headers["content-type"], json.loads(body)))
                    self.send_response(200)
                self.send_header("content-length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1/logs"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def records(self):
        return [record for _, _, batch in self.batches for record in batch["resourceLogs"][0]["scopeLogs"][0]["logRecords"]]


async def test_decision_logs_reach_a_file_and_an_otlp_collector(stack, tmp_path):
    build, policies, _ = stack
    collector = Collector()
    log = tmp_path / "decisions" / "sandbox.jsonl"
    try:
        app = build(decision_log=str(log), otlp_endpoint=collector.url)
        async with app.router.lifespan_context(app), signed_in(app) as http:
            exporter = app.state.outbound.decisions
            exporter.start()                                          # OTLP starts from now; the file from its cursor
            await held_change(app, policies)
            collector.fail = 1
            await exporter.export_once()                              # collector down: nothing lost, retried next time
            assert collector.batches == [] and "503" in exporter.status()["last_error"]
            await exporter.export_once()
            lines = [json.loads(line) for line in log.read_text().splitlines()]
            assert exporter.status()["last_error"] is None
            status = (await http.get("/api/integrations/exports")).json()["decision_log"]
            assert status["exported"] == {"file": len(lines), "otlp": len(lines)}

        held = [line for line in lines if line["status"] == "WAITING_POLICY"]
        assert held and held[0]["failed_checks"][0] == "training" and held[0]["workspace"] == "sandbox"
        assert {line["status"] for line in lines} >= {"QUEUED", "DELIVERED", "WAITING_POLICY"}
        assert [line["event_id"] for line in lines] == sorted({line["event_id"] for line in lines})
        records = collector.records()
        assert len(records) == len(lines)
        path, kind, batch = collector.batches[0]
        assert path == "/v1/logs" and kind == "application/json"
        resource = {a["key"]: a["value"]["stringValue"] for a in batch["resourceLogs"][0]["resource"]["attributes"]}
        assert resource == {"service.name": "privora", "privora.workspace": "sandbox"}
        warn = next(r for r in records if r["severityText"] == "WARN")
        attributes = {a["key"]: a["value"] for a in warn["attributes"]}
        assert attributes["privora.status"] == {"stringValue": "WAITING_POLICY"} and int(warn["timeUnixNano"]) > 0
        assert not any(canary in log.read_text() + json.dumps(collector.batches) for canary in CANARIES)

        # A restart resumes the file after its last line: nothing written twice.
        again = build(decision_log=str(log))
        resumed = DecisionLog(again.state.outbound.ctx)
        resumed.start()
        await resumed.export_once()
        assert len(log.read_text().splitlines()) == len(lines)
    finally:
        collector.server.shutdown()


def test_event_shim_falls_back_to_a_local_registry(monkeypatch):
    # Simulate a checkout without the hub. The real module is put back afterwards rather than re-imported,
    # since importing privora.events twice would declare its database model twice.
    original = sys.modules.get("privora.events")
    monkeypatch.setitem(sys.modules, "privora.events", None)
    module = importlib.reload(importlib.import_module("privora.integrations._events"))
    try:
        assert module.HUB is False
        got = []

        def broken(_):
            raise RuntimeError("one bad subscriber")

        module.subscribe(broken)
        module.subscribe(got.append)
        module.publish({"id": "1", "type": "test"})
        assert got == [{"id": "1", "type": "test"}]
        module.unsubscribe(got.append)
        module.unsubscribe(broken)
        module.publish({"id": "2", "type": "test"})
        assert len(got) == 1
    finally:
        if original is not None:
            sys.modules["privora.events"] = original
        else:
            monkeypatch.delitem(sys.modules, "privora.events")
        importlib.reload(module)
        assert module.HUB is (original is not None)


def test_settings_come_from_the_workspace_env_file(monkeypatch, tmp_path):
    from integration_harness import ADMIN, MCP, TOKENS
    from privora.live_config import LiveSettings

    env = tmp_path / ".env.sandbox"
    env.write_text("LIVE_SMTP_URL=smtps://mailer:p%40ss-word-999@smtp.example.com\nLIVE_EMAIL_FROM=privora@example.com\n"
                   "LIVE_EMAIL_TO=a@example.com, b@example.com\nLIVE_EMAIL_PEOPLE=ana=ana@example.com\n"
                   "ELEVENLABS_API_KEY=el-secret-key-1234567890\nLIVE_SLACK_WEBHOOK=https://hooks.slack.com/services/T/B/X\n"
                   "LIVE_OTLP_ENDPOINT=http://127.0.0.1:4318/v1/logs\nLIVE_EMAIL_SCHEDULE=off\n", encoding="utf-8")
    monkeypatch.setenv("PRIVORA_LIVE_CONFIG", str(env))
    base = LiveSettings("sqlite://", ADMIN, MCP, frozenset(), workspace="sandbox", actor_tokens=TOKENS)
    loaded = config.load(base)
    smtp = loaded.smtp
    assert (smtp.host, smtp.port, smtp.implicit_tls, smtp.username, smtp.password) == ("smtp.example.com", 465, True, "mailer", "p@ss-word-999")
    assert loaded.email_to == ("a@example.com", "b@example.com") and loaded.email_people == {"ana": "ana@example.com"}
    assert loaded.voice_ready and not loaded.email_schedule and loaded.otlp_endpoint.endswith("/v1/logs")
    assert "p@ss" not in repr(loaded) and "el-secret" not in repr(loaded) and "hooks.slack" not in repr(loaded)

    for line, words in (("LIVE_SMTP_URL=http://smtp.example.com", "smtp://"), ("LIVE_SMTP_URL=smtp://h:99999", "valid"),
                        ("LIVE_EMAIL_TO=not-an-address", "LIVE_EMAIL_TO"), ("LIVE_EMAIL_PEOPLE=ana", "LIVE_EMAIL_PEOPLE"),
                        ("LIVE_OTLP_ENDPOINT=http://collector.example/v1/logs", "https://"),
                        ("LIVE_EMAIL_DIGEST_HOUR=25", "0-23"), ("LIVE_EMAIL_SCHEDULE=sometimes", "on or off"),
                        ("ELEVENLABS_VOICE_ID=../../x", "voice ID")):
        env.write_text(line + "\n", encoding="utf-8")
        with pytest.raises(ValueError, match=words) as problem:
            config.load(base)
        assert "99999" not in str(problem.value) or "valid" in words
    monkeypatch.delenv("PRIVORA_LIVE_CONFIG")
    off = config.load(base)
    assert not (off.email_ready or off.voice_ready or off.slack_webhook or off.voice_agent_token or off.decision_log)
