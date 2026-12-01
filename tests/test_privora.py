from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from privora.db import Base, Change, Rule, Service
from privora.engine import evaluate
from privora.monitor import DRIFT, SAFE, observe


def test_engine():
    service = SimpleNamespace(enabled=True, status="APPROVED", current_version=1, approved_version=1,
                              verified_no_training=True, reason="POLICY_APPROVED")
    rule = SimpleNamespace(allow_public=True, no_training=True)
    assert evaluate("CONFIDENTIAL", service, rule).decision == "ALLOW"
    assert evaluate("PRIVATE", service, rule).reason == "UNKNOWN_CLASSIFICATION"
    assert evaluate("CONFIDENTIAL", None, rule).reason == "UNKNOWN_DESTINATION"
    service.verified_no_training = False
    assert evaluate("CONFIDENTIAL", service, rule).reason == "AI_TRAINING_CONFLICT"
    service.status, service.reason = "RESTRICTED", "AI_TRAINING_CONFLICT"
    assert evaluate("CONFIDENTIAL", service, rule).decision == "BLOCK"
    assert evaluate("PUBLIC", service, rule).decision == "ALLOW"
    rule.allow_public = False
    assert evaluate("PUBLIC", service, rule).decision == "BLOCK"
    service.status = "UNKNOWN"
    assert evaluate("CONFIDENTIAL", service, rule).decision == "REVIEW_REQUIRED"
    service.status, service.current_version = "APPROVED", 2
    assert evaluate("CONFIDENTIAL", service, rule).decision == "REVIEW_REQUIRED"


async def test_malformed_extraction_records_failure_without_affecting_enforcement():
    class Malformed:
        async def extract(self, passages):
            return [{"status": "APPROVED"}]

    db_factory = sessionmaker(create_engine("sqlite://"), expire_on_commit=False)
    Base.metadata.create_all(db_factory.kw["bind"])
    with db_factory.begin() as db:
        db.add(Rule(id="test-org", no_training=True, allow_public=True))
        service = Service(id="provider", name="Provider", source="https://policy.example/privacy")
        db.add(service)
        db.flush()
        await observe(db, service, SAFE, Malformed(), organization_id="test-org")
        service.status, service.approved_version = "APPROVED", service.current_version
        version, change = await observe(db, service, DRIFT, Malformed(), organization_id="test-org")
        assert version.number == 2
        assert (change.analysis_status, change.clauses) == ("FAILED", [])
        assert change.passages == [{"old": SAFE, "new": DRIFT}]
        assert (service.status, service.approved_version, service.reason) == (
            "REVIEW_REQUIRED", None, "AI_TRAINING_CONFLICT",
        )
        assert db.query(Change).count() == 2


def test_no_language_model_settings_or_extractor_remain(monkeypatch, tmp_path):
    import dataclasses

    from privora import monitor
    from privora.live_config import LiveSettings

    assert not hasattr(monitor, "ChatExtractor")
    # What the pipeline still imports from the monitor module stays available.
    for name in ("normalize", "changed_passages", "LIMIT", "USER_AGENT", "DRIFT", "SAFE", "observe", "MockExtractor"):
        assert hasattr(monitor, name), name
    assert not {f.name for f in dataclasses.fields(LiveSettings)} & {"chat_url", "chat_model", "chat_key"}

    # Old LIVE_LLM_* lines in a settings file are ignored rather than validated or used.
    config = tmp_path / "ws.env"
    monkeypatch.setenv("PRIVORA_LIVE_CONFIG", str(config))
    config.write_text("LIVE_ADMIN_SECRET=local-test-admin-secret-not-real\nLIVE_MCP_SECRET=local-test-mcp-secret-not-real-x\n"
                      "LIVE_WORKSPACE=sandbox\nLIVE_DATABASE_URL=postgresql+psycopg://privora_sandbox:x@localhost/privora_sandbox\n"
                      "LIVE_LLM_URL=https://llm.example/v1\n")
    assert LiveSettings.load().workspace == "sandbox"
