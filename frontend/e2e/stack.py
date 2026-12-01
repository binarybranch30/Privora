"""Throwaway workspace for the dashboard's end-to-end suite (frontend/e2e).

    python frontend/e2e/stack.py up   <dir> --site-port 3132
    python frontend/e2e/stack.py down <dir>

`up` creates a PostgreSQL role and database `privora_e2e` (dropping any left over from an earlier run),
a copy of the Sandbox registry whose workspace is `e2e` and whose providers are read from the suite's own
Policy Sandbox site, a loopback certificate, actor tokens and an env file, all inside <dir>, and runs the
migrations. `down` drops the database and role. It never touches `.env.<workspace>`, `secrets/` or any
other workspace's database or role, so it is safe next to a running demo stack.

The admin connection comes from E2E_PG_ADMIN_URL (default postgresql://privora@127.0.0.1:25439/postgres).
"""
import argparse
import json
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from psycopg import sql  # noqa: E402

from privora.registry import load_registry  # noqa: E402

WORKSPACE = "e2e"
ROLE = f"privora_{WORKSPACE}"
ADMIN_URL = os.environ.get("E2E_PG_ADMIN_URL", "postgresql://privora@127.0.0.1:25439/postgres")


def admin():
    return psycopg.connect(ADMIN_URL, autocommit=True)


def drop(connection):
    connection.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(ROLE)))
    connection.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(ROLE)))


def registry_text(site_port):
    text = (ROOT / "workspaces" / "sandbox.toml").read_text(encoding="utf-8")
    text, count = re.subn(r'(?m)^id = "sandbox"$', f'id = "{WORKSPACE}"', text, count=1)
    if count != 1:
        raise SystemExit("workspaces/sandbox.toml no longer declares id = \"sandbox\"")
    # Read terms every 2 s so the suite doesn't wait on the demo's cadence.
    text = re.sub(r"(?m)^check_seconds = \d+", "check_seconds = 2", text, count=1)
    text = text.replace("https://127.0.0.1:8450/", f"https://127.0.0.1:{site_port}/")
    vault = (ROOT / "workspaces" / "sandbox" / "vault").as_posix()
    return re.sub(r'(?m)^root = "sandbox/vault"$', f'root = "{vault}"', text)


def up(directory, site_port):
    directory.mkdir(parents=True, exist_ok=True)
    registry_path = directory / "e2e.toml"
    registry_path.write_text(registry_text(site_port), encoding="utf-8")
    registry = load_registry(registry_path)
    if registry.workspace.id != WORKSPACE or not registry.actors:
        raise SystemExit("The e2e registry didn't load as expected")

    password = secrets.token_urlsafe(24)
    with admin() as connection:
        drop(connection)
        connection.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(ROLE), sql.Literal(password)))
        connection.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(ROLE), sql.Identifier(ROLE)))
        connection.execute(sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(sql.Identifier(ROLE)))
        connection.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(ROLE), sql.Identifier(ROLE)))
        host, port = connection.info.host, connection.info.port

    cert = directory / "policy-site"
    subprocess.run([sys.executable, "-m", "scripts.make_dev_cert", str(cert), "--days", "2"], cwd=ROOT, check=True, capture_output=True)
    tokens = {actor.id: secrets.token_urlsafe(32) for actor in registry.actors}
    (directory / "actors.env").write_text("".join(f"{key}={value}\n" for key, value in tokens.items()), encoding="utf-8")
    database_url = f"postgresql+psycopg://{ROLE}:{password}@{host}:{port}/{ROLE}"
    values = {
        "LIVE_WORKSPACE": WORKSPACE,
        "LIVE_REGISTRY": registry_path.as_posix(),
        "LIVE_DATABASE_URL": database_url,
        "LIVE_ADMIN_SECRET": secrets.token_urlsafe(32),
        "LIVE_MCP_SECRET": secrets.token_urlsafe(32),
        "LIVE_ACTOR_TOKENS": (directory / "actors.env").as_posix(),
        "LIVE_POLICY_HOSTS": "",
        "LIVE_POLICY_FIXTURE_CA": f"{cert}.crt",
        "LIVE_DASHBOARD_URL": "http://127.0.0.1:3130",
    }
    env_path = directory / "e2e.env"
    env_path.write_text("".join(f"{key}={value}\n" for key, value in values.items()), encoding="utf-8")
    config = Config(str(ROOT / "alembic.ini"))
    config.attributes["database_url"] = database_url
    command.upgrade(config, "head")
    # What the Playwright global setup needs; the admin secret stays in files under <dir> (a temp folder).
    print(json.dumps({"env": str(env_path), "tokens": str(directory / "actors.env"), "cert": f"{cert}.crt", "key": f"{cert}.key",
                      "admin_secret": values["LIVE_ADMIN_SECRET"]}))


def down(directory):
    with admin() as connection:
        drop(connection)
    print(json.dumps({"dropped": ROLE, "dir": str(directory)}))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("action", choices=["up", "down"])
    parser.add_argument("dir")
    parser.add_argument("--site-port", type=int, default=3132)
    args = parser.parse_args()
    directory = Path(args.dir).resolve()
    if args.action == "up":
        up(directory, args.site_port)
    else:
        down(directory)


if __name__ == "__main__":
    main()
