"""Create (or refresh) one workspace's isolated database, secrets and actor credentials.

    python -m scripts.provision_workspace sandbox --hosts policies.example.com
    python -m scripts.provision_workspace sandbox --admin-url postgresql://postgres@127.0.0.1:5432/postgres

Creates the PostgreSQL role and database privora_<workspace>, writes .env.<workspace> and
secrets/<workspace>-actors.env (both git-ignored), and runs the migrations. Re-running keeps
existing secrets and only adds tokens for new actors.

The database is reached in one of two ways:
- the Compose container (default): SQL runs through `docker exec <container> psql`;
- any PostgreSQL server (--admin-url, or PRIVORA_DATABASE_ADMIN_URL): SQL runs over a direct
  connection as a role that may create roles and databases, so Docker isn't needed.
"""
import argparse
import os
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
ADMIN_SCHEMES = {"postgres", "postgresql", "postgresql+psycopg"}


class DockerDatabase:
    """Run SQL as the superuser inside the Compose container."""

    def __init__(self, container, superuser, port):
        if not shutil.which("docker"):
            raise SystemExit("Docker is required to provision the database "
                             "(or pass --admin-url / set PRIVORA_DATABASE_ADMIN_URL to use a local PostgreSQL)")
        self.container, self.superuser = container, superuser
        self.host, self.port = "127.0.0.1", port

    def run(self, statement, *params):
        sql = statement.replace("%s", "{}").format(*(quote_literal(value) for value in params))
        result = subprocess.run(["docker", "exec", "-i", self.container, "psql", "-U", self.superuser, "-d", "postgres",
                                 "-v", "ON_ERROR_STOP=1", "-qAt"], input=sql, text=True, capture_output=True)
        if result.returncode:
            raise SystemExit(f"psql failed: {result.stderr.strip()}")
        return result.stdout.strip()

    def close(self):
        pass


class DirectDatabase:
    """Run SQL over a direct connection (no Docker), as a role that can create roles and databases."""

    def __init__(self, url):
        import psycopg

        parts = urlsplit(url)
        if parts.scheme not in ADMIN_SCHEMES or not parts.hostname:
            raise SystemExit("The admin URL must look like postgresql://USER[:PASSWORD]@HOST:PORT/postgres")
        self.host, self.port = parts.hostname, parts.port or 5432
        where = f"{parts.username or 'default user'}@{self.host}:{self.port}"
        try:
            self.connection = psycopg.connect(parts._replace(scheme="postgresql").geturl(), autocommit=True, connect_timeout=10)
        except psycopg.Error as error:
            # The message never includes the password; only the user, host and port are named.
            reason = str(error).strip().splitlines()[-1] if str(error).strip() else type(error).__name__
            raise SystemExit(f"Could not connect to PostgreSQL as {where}: {reason}") from None
        self.where = where

    def run(self, statement, *params):
        from psycopg import sql

        query = sql.SQL(statement.replace("%s", "{}")).format(*(sql.Literal(value) for value in params))
        try:
            with self.connection.cursor() as cursor:
                cursor.execute(query)
                row = cursor.fetchone() if cursor.description else None
        except Exception as error:  # noqa: BLE001 - report without echoing statements (they may hold a password)
            raise SystemExit(f"PostgreSQL refused a provisioning step as {self.where}: {type(error).__name__}: "
                             f"{str(error).strip().splitlines()[0] if str(error).strip() else ''}") from None
        return "" if row is None else str(row[0])

    def close(self):
        self.connection.close()


def quote_literal(value):
    return "'" + str(value).replace("'", "''") + "'"


def ensure_database(database, role, password):
    """Create or update the workspace role and its own database. Identifiers are validated, values quoted."""
    if not re.fullmatch(r"privora_[a-z][a-z0-9_]{1,30}", role):
        raise SystemExit("Unexpected role name")
    if database.run("SELECT 1 FROM pg_roles WHERE rolname = %s;", role):
        database.run(f"ALTER ROLE {role} LOGIN PASSWORD %s;", password)
    else:
        database.run(f"CREATE ROLE {role} LOGIN PASSWORD %s;", password)
    if not database.run("SELECT 1 FROM pg_database WHERE datname = %s;", role):
        database.run(f"CREATE DATABASE {role} OWNER {role};")
    database.run(f"REVOKE CONNECT ON DATABASE {role} FROM PUBLIC;")
    database.run(f"GRANT CONNECT ON DATABASE {role} TO {role};")


def display_path(path, base):
    path = Path(path).resolve()
    try:
        return str(path.relative_to(base)).replace("\\", "/")
    except ValueError:
        return str(path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("workspace")
    parser.add_argument("--registry", help="Defaults to workspaces/<workspace>.toml")
    parser.add_argument("--container", default="privora-db-1")
    parser.add_argument("--superuser", default="privora")
    parser.add_argument("--port", type=int, default=25439, help="Port of the Compose database (ignored with --admin-url)")
    parser.add_argument("--admin-url", default=os.environ.get("PRIVORA_DATABASE_ADMIN_URL", ""),
                        help="Connect directly to this PostgreSQL server as a role that can create roles and databases, "
                             "instead of using docker exec (default: $PRIVORA_DATABASE_ADMIN_URL)")
    parser.add_argument("--output-dir", default=str(ROOT),
                        help="Where .env.<workspace> and secrets/ are written (default: the repository)")
    parser.add_argument("--hosts", default="", help="Comma-separated HTTPS hosts this workspace may fetch policies from "
                                                    "(default: every non-fixture policy URL in the registry)")
    parser.add_argument("--fixture-ca", default="", help="Certificate for loopback fixture policy sources")
    args = parser.parse_args(argv)

    workspace = args.workspace
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,30}", workspace):
        raise SystemExit("Workspace names are short lowercase identifiers")
    registry_path = Path(args.registry or ROOT / "workspaces" / f"{workspace}.toml").resolve()
    registry = load_registry(registry_path)
    if registry.workspace.id != workspace:
        raise SystemExit(f"{registry_path} declares workspace '{registry.workspace.id}'")
    output = Path(args.output_dir).resolve()
    if not output.is_dir():
        raise SystemExit(f"Output folder {output} does not exist")

    database = DirectDatabase(args.admin_url) if args.admin_url else DockerDatabase(args.container, args.superuser, args.port)
    env_path = output / f".env.{workspace}"
    existing = dotenv_values(env_path) if env_path.exists() else {}
    role = f"privora_{workspace}"
    password = re.search(r"://[^:]+:([^@]+)@", existing.get("LIVE_DATABASE_URL", "") or "")
    password = password.group(1) if password else secrets.token_urlsafe(24)
    try:
        ensure_database(database, role, password)
    finally:
        database.close()

    secrets_dir = output / "secrets"
    secrets_dir.mkdir(exist_ok=True)
    tokens_path = secrets_dir / f"{workspace}-actors.env"
    tokens = dict(dotenv_values(tokens_path)) if tokens_path.exists() else {}
    for actor in registry.actors:
        tokens.setdefault(actor.id, secrets.token_urlsafe(32))
    tokens_path.write_text("".join(f"{key}={value}\n" for key, value in tokens.items()), encoding="utf-8")

    hosts = args.hosts or ",".join(sorted({urlsplit(item.policy_url).hostname for item in registry.monitored().values()
                                           if not item.fixture}))
    host = database.host if ":" not in database.host else f"[{database.host}]"
    values = {
        "LIVE_WORKSPACE": workspace,
        # Relative to the repository when the registry is inside it (the instance runs from there).
        "LIVE_REGISTRY": display_path(registry_path, ROOT),
        "LIVE_DATABASE_URL": f"postgresql+psycopg://{role}:{password}@{host}:{database.port}/{role}",
        "LIVE_ADMIN_SECRET": existing.get("LIVE_ADMIN_SECRET") or secrets.token_urlsafe(32),
        "LIVE_MCP_SECRET": existing.get("LIVE_MCP_SECRET") or secrets.token_urlsafe(32),
        "LIVE_ACTOR_TOKENS": f"secrets/{workspace}-actors.env",
        "LIVE_POLICY_HOSTS": hosts,
        "LIVE_POLICY_FIXTURE_CA": args.fixture_ca or existing.get("LIVE_POLICY_FIXTURE_CA", ""),
        # Approved 2026-12-02 (docs/ARCHITECTURE_DECISIONS.md). On for every workspace; set a line to "off" to opt out.
        "LIVE_EVENT_HUB": existing.get("LIVE_EVENT_HUB") or "on",
        "LIVE_AUTOMATION_TOKENS": existing.get("LIVE_AUTOMATION_TOKENS") or "on",
        "LIVE_NOTICES": existing.get("LIVE_NOTICES") or "on",
        # Lets an ElevenLabs agent call the read-only "Ask Privora" tools; give the agent this value as its header.
        "LIVE_VOICE_AGENT_TOKEN": existing.get("LIVE_VOICE_AGENT_TOKEN") or secrets.token_urlsafe(32),
    }
    for key, value in existing.items():
        values.setdefault(key, value or "")
    env_path.write_text("".join(f"{key}={value}\n" for key, value in values.items()), encoding="utf-8")

    config = Config(str(ROOT / "alembic.ini"))
    config.attributes["database_url"] = values["LIVE_DATABASE_URL"]
    command.upgrade(config, "head")
    print(f"Workspace '{workspace}' ready: {display_path(env_path, ROOT)}, {display_path(tokens_path, ROOT)}, "
          f"database {role} on {database.host}:{database.port}")


if __name__ == "__main__":
    sys.exit(main())
