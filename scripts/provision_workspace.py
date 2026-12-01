"""Create (or refresh) one workspace's isolated database, secrets and actor credentials.

    python -m scripts.provision_workspace sandbox --hosts policies.example.com

Creates the PostgreSQL role and database privora_<workspace> in the Compose database,
writes .env.<workspace> and secrets/<workspace>-actors.env (both git-ignored), and runs
the migrations. Re-running keeps existing secrets and only adds tokens for new actors.
"""
import argparse
import re
import secrets
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from alembic import command
from alembic.config import Config
from dotenv import dotenv_values

from privora.registry import load_registry

ROOT = Path(__file__).resolve().parent.parent


def psql(container, superuser, sql):
    result = subprocess.run(["docker", "exec", "-i", container, "psql", "-U", superuser, "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-qAt"],
                            input=sql, text=True, capture_output=True)
    if result.returncode:
        raise SystemExit(f"psql failed: {result.stderr.strip()}")
    return result.stdout.strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("workspace")
    parser.add_argument("--registry", help="Defaults to workspaces/<workspace>.toml")
    parser.add_argument("--container", default="privora-db-1")
    parser.add_argument("--superuser", default="privora")
    parser.add_argument("--port", type=int, default=25439)
    parser.add_argument("--hosts", default="", help="Comma-separated HTTPS hosts this workspace may fetch policies from "
                                                    "(default: every non-fixture policy URL in the registry)")
    parser.add_argument("--fixture-ca", default="", help="Certificate for loopback fixture policy sources")
    args = parser.parse_args()

    workspace = args.workspace
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,30}", workspace):
        raise SystemExit("Workspace names are short lowercase identifiers")
    registry_path = Path(args.registry or ROOT / "workspaces" / f"{workspace}.toml")
    registry = load_registry(registry_path)
    if registry.workspace.id != workspace:
        raise SystemExit(f"{registry_path} declares workspace '{registry.workspace.id}'")
    if not shutil.which("docker"):
        raise SystemExit("Docker is required to provision the database")

    env_path = ROOT / f".env.{workspace}"
    existing = dotenv_values(env_path) if env_path.exists() else {}
    role = f"privora_{workspace}"
    password = re.search(r"://[^:]+:([^@]+)@", existing.get("LIVE_DATABASE_URL", "") or "")
    password = password.group(1) if password else secrets.token_urlsafe(24)
    if not psql(args.container, args.superuser, f"SELECT 1 FROM pg_roles WHERE rolname = '{role}';"):
        psql(args.container, args.superuser, f"CREATE ROLE {role} LOGIN PASSWORD '{password}';")
    else:
        psql(args.container, args.superuser, f"ALTER ROLE {role} LOGIN PASSWORD '{password}';")
    if not psql(args.container, args.superuser, f"SELECT 1 FROM pg_database WHERE datname = '{role}';"):
        psql(args.container, args.superuser, f"CREATE DATABASE {role} OWNER {role};")
    psql(args.container, args.superuser, f"REVOKE CONNECT ON DATABASE {role} FROM PUBLIC; GRANT CONNECT ON DATABASE {role} TO {role};")

    secrets_dir = ROOT / "secrets"
    secrets_dir.mkdir(exist_ok=True)
    tokens_path = secrets_dir / f"{workspace}-actors.env"
    tokens = dict(dotenv_values(tokens_path)) if tokens_path.exists() else {}
    for actor in registry.actors:
        tokens.setdefault(actor.id, secrets.token_urlsafe(32))
    tokens_path.write_text("".join(f"{key}={value}\n" for key, value in tokens.items()), encoding="utf-8")

    hosts = args.hosts or ",".join(sorted({urlsplit(item.policy_url).hostname for item in registry.monitored().values()
                                           if not item.fixture}))
    values = {
        "LIVE_WORKSPACE": workspace,
        "LIVE_REGISTRY": str(registry_path.relative_to(ROOT)).replace("\\", "/"),
        "LIVE_DATABASE_URL": f"postgresql+psycopg://{role}:{password}@127.0.0.1:{args.port}/{role}",
        "LIVE_ADMIN_SECRET": existing.get("LIVE_ADMIN_SECRET") or secrets.token_urlsafe(32),
        "LIVE_MCP_SECRET": existing.get("LIVE_MCP_SECRET") or secrets.token_urlsafe(32),
        "LIVE_ACTOR_TOKENS": f"secrets/{workspace}-actors.env",
        "LIVE_POLICY_HOSTS": hosts,
        "LIVE_POLICY_FIXTURE_CA": args.fixture_ca or existing.get("LIVE_POLICY_FIXTURE_CA", ""),
    }
    for key, value in existing.items():
        values.setdefault(key, value or "")
    env_path.write_text("".join(f"{key}={value}\n" for key, value in values.items()), encoding="utf-8")

    config = Config(str(ROOT / "alembic.ini"))
    config.attributes["database_url"] = values["LIVE_DATABASE_URL"]
    command.upgrade(config, "head")
    print(f"Workspace '{workspace}' ready: {env_path.name}, {tokens_path.relative_to(ROOT)}, database {role}")


if __name__ == "__main__":
    sys.exit(main())
