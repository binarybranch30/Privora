"""A throwaway Privora instance for trying agent clients and integrations on one machine.

    uv run python integrations/clients/scratch_instance.py --port 3162 --dir /tmp/privora-scratch

SQLite instead of PostgreSQL, a fictional two-service registry, and each service's terms read from a text file in
`<dir>/terms/<service>.txt` instead of the web (edit the file, then refresh the service, to change the terms). It runs
the real gateway, engine, queue, receivers and MCP endpoint. Not for production: it skips LiveSettings' database checks.

It prints the admin secret and the actor tokens. With `--fake-voice` the ElevenLabs API is replaced by a local tone
generator so the dashboard's spoken alerts can be exercised without a key (no request leaves the machine).
"""
import argparse
import io
import math
import os
import secrets
import struct
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

SAFE = ("We do not use customer content to train our models. We retain customer content for 14 days. "
        "We share customer content only with service providers who process it on our behalf. "
        "No human reviews customer content except to investigate abuse.")


def registry(vault):
    from privora.registry import Registry

    return Registry.model_validate({
        "workspace": {"id": "sandbox", "name": "Scratch Co", "environment": "sandbox", "auto_authorize": True,
                      "check_seconds": 30, "stale_seconds": 3600},
        "rule": {"id": "scratch-rule", "version": 1, "confidential": {
            "training": ["PROHIBITED", "OPT_IN"], "retention_max_days": 30,
            "sharing": ["NONE", "SERVICE_PROVIDERS_ONLY"], "human_review": ["NONE", "ABUSE_ONLY"]}},
        "sources": [{"id": "vault", "name": "Vault", "kind": "vault", "root": str(vault)}],
        "providers": [
            {"id": "coder", "name": "CodePilot", "policy_url": "https://policy.invalid/p/coder/privacy", "processors": ["code_findings", "summarize"]},
            {"id": "helpdesk", "name": "HelpDesk AI", "policy_url": "https://policy.invalid/p/helpdesk/privacy", "processors": ["ticket_classify"]},
        ],
        "actors": [{"id": "riya", "name": "Riya", "department": "Engineering"}, {"id": "ben", "name": "Ben", "department": "Support"}],
        "resources": [
            {"id": "payment-diff", "source": "vault", "path": "payment.py", "classification": "CONFIDENTIAL", "title": "Payment service diff"},
            {"id": "launch-note", "source": "vault", "path": "launch.md", "classification": "PUBLIC", "title": "Launch note"},
            {"id": "ticket-42", "source": "vault", "path": "ticket.txt", "classification": "CONFIDENTIAL", "title": "Ticket 42"},
        ],
        "workflows": [
            {"id": "riya-review", "name": "Code review", "actor": "riya", "provider": "coder", "operation": "code_review",
             "processor": "code_findings", "resources": ["payment-diff"]},
            {"id": "riya-public", "name": "Public summary", "actor": "riya", "provider": "coder", "operation": "summarize",
             "processor": "summarize", "resources": ["launch-note"]},
            {"id": "ben-triage", "name": "Triage", "actor": "ben", "provider": "helpdesk", "operation": "ticket_triage",
             "processor": "ticket_classify", "resources": ["ticket-42"]},
        ],
    })


def tone(seconds=0.6, rate=16000):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"".join(struct.pack("<h", int(6000 * math.sin(2 * math.pi * 440 * i / rate))) for i in range(int(seconds * rate))))
    return buffer.getvalue()


def main():
    parser = argparse.ArgumentParser(description="Throwaway local Privora instance")
    parser.add_argument("--port", type=int, default=3162)
    parser.add_argument("--dir", required=True)
    parser.add_argument("--dashboard", default="http://127.0.0.1:3160")
    parser.add_argument("--fake-voice", action="store_true")
    parser.add_argument("--voice-agent-token", default="")
    args = parser.parse_args()

    import httpx
    import uvicorn
    from alembic import command
    from alembic.config import Config

    from privora import integrations
    from privora.app import create_app
    from privora.integrations.config import IntegrationSettings
    from privora.live_config import LiveSettings

    base = Path(args.dir).resolve()
    (base / "vault").mkdir(parents=True, exist_ok=True)
    (base / "terms").mkdir(exist_ok=True)
    (base / "vault" / "payment.py").write_text('def charge(card):\n    return gateway.charge(card, key="sk_scratch_not_real")\n')
    (base / "vault" / "launch.md").write_text("Scratch Co launches its new dashboard for everyone next week.\n")
    (base / "vault" / "ticket.txt").write_text("Subject: Refund\nCustomer asks for a refund of order 1234.\n")
    for name in ("coder", "helpdesk"):
        terms = base / "terms" / f"{name}.txt"
        if not terms.exists():
            terms.write_text(SAFE)
    secrets_file = base / "secrets.env"
    if secrets_file.exists():
        values = dict(line.split("=", 1) for line in secrets_file.read_text().splitlines() if "=" in line)
    else:
        values = {"ADMIN": secrets.token_urlsafe(24), "MCP": secrets.token_urlsafe(24),
                  "riya": secrets.token_urlsafe(24), "ben": secrets.token_urlsafe(24)}
        secrets_file.write_text("".join(f"{key}={value}\n" for key, value in values.items()))
        os.chmod(secrets_file, 0o600)

    url = f"sqlite:///{(base / 'scratch.db').as_posix()}"
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    config.attributes["database_url"] = url
    command.upgrade(config, "head")

    async def fetch(target, hosts, fixture_ca=""):
        return target, (base / "terms" / f"{target.split('/p/')[1].split('/')[0]}.txt").read_text()

    tokens = {"riya": values["riya"], "ben": values["ben"]}
    chosen = IntegrationSettings(workspace="sandbox", dashboard_url=args.dashboard, logs_dir=str(base / "logs"),
                                 elevenlabs_api_key="scratch-fake-key" if args.fake_voice else "",
                                 voice_agent_token=args.voice_agent_token)
    integrations.load_settings = lambda _: chosen.validate(other_secrets=[values["ADMIN"], values["MCP"], *tokens.values()])
    settings = LiveSettings(url, values["ADMIN"], values["MCP"], frozenset({"policy.invalid"}), workspace="sandbox",
                            actor_tokens=tokens, dashboard_url=args.dashboard)
    app = create_app(settings, registry(base / "vault"), fetch=fetch, schedule=True)
    if args.fake_voice:
        sound = tone()
        app.state.integrations.set_transport(httpx.MockTransport(lambda request: httpx.Response(200, content=sound,
                                                                                                headers={"content-type": "audio/wav"})))
    print(f"Scratch Privora on http://127.0.0.1:{args.port}  (MCP: http://127.0.0.1:{args.port}/mcp/)")
    print(f"Admin secret, MCP secret and actor tokens: {secrets_file}")
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
