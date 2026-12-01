"""Launcher helpers: provisioning without Docker, and the registry copy used when the local site moves port."""
import os
import secrets
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from dotenv import dotenv_values

from privora.registry import load_registry
from scripts import local_registry, provision_workspace
from scripts.provision_workspace import DirectDatabase, DockerDatabase, ensure_database, quote_literal

ROOT = Path(__file__).resolve().parent.parent


class RecordingDatabase:
    def __init__(self, existing=()):
        self.statements, self.existing = [], set(existing)

    def run(self, statement, *params):
        rendered = statement.replace("%s", "{}").format(*(quote_literal(value) for value in params))
        self.statements.append(rendered)
        if "FROM pg_roles" in rendered:
            return "1" if "role" in self.existing else ""
        if "FROM pg_database" in rendered:
            return "1" if "database" in self.existing else ""
        return ""


def test_new_workspace_gets_its_own_role_and_database():
    database = RecordingDatabase()
    ensure_database(database, "privora_demo", "pa'ss")
    joined = "\n".join(database.statements)
    assert "CREATE ROLE privora_demo LOGIN PASSWORD 'pa''ss';" in joined
    assert "CREATE DATABASE privora_demo OWNER privora_demo;" in joined
    assert "REVOKE CONNECT ON DATABASE privora_demo FROM PUBLIC;" in joined
    assert "GRANT CONNECT ON DATABASE privora_demo TO privora_demo;" in joined


def test_existing_workspace_is_updated_not_recreated():
    database = RecordingDatabase(existing={"role", "database"})
    ensure_database(database, "privora_demo", "secret")
    joined = "\n".join(database.statements)
    assert "ALTER ROLE privora_demo LOGIN PASSWORD 'secret';" in joined
    assert "CREATE ROLE" not in joined and "CREATE DATABASE" not in joined


@pytest.mark.parametrize("role", ["postgres", "privora_x; DROP DATABASE y", "privora_", "PRIVORA_DEMO"])
def test_unexpected_role_names_are_refused(role):
    with pytest.raises(SystemExit):
        ensure_database(RecordingDatabase(), role, "secret")


@pytest.mark.parametrize("url", ["mysql://root@127.0.0.1/postgres", "postgresql:///postgres", "127.0.0.1:5432"])
def test_admin_url_must_be_a_postgres_server_address(url):
    with pytest.raises(SystemExit, match="admin URL"):
        DirectDatabase(url)


def test_a_failed_connection_never_shows_the_password():
    password = "not-a-real-password-" + secrets.token_hex(4)
    with pytest.raises(SystemExit) as raised:
        DirectDatabase(f"postgresql://someone:{password}@127.0.0.1:1/postgres")
    message = str(raised.value)
    assert "someone@127.0.0.1:1" in message
    assert password not in message


def test_docker_path_explains_the_alternative_when_docker_is_missing(monkeypatch):
    monkeypatch.setattr(provision_workspace.shutil, "which", lambda name: None)
    with pytest.raises(SystemExit, match="admin-url"):
        DockerDatabase("privora-db-1", "privora", 25439)


# --------------------------------------------------------------------- the registry copy for a moved port

def test_moved_policy_site_port_changes_only_loopback_fixture_addresses(tmp_path):
    target = tmp_path / "copy" / "sandbox.local.toml"
    copy = local_registry.write_local_registry(ROOT / "workspaces" / "sandbox.toml", target, 3140)
    original = load_registry(ROOT / "workspaces" / "sandbox.toml")
    assert copy.workspace.id == "sandbox"
    for before, after in zip(original.providers, copy.providers):
        assert after.fixture == before.fixture
        if before.fixture:
            assert after.policy_url == before.policy_url.replace("127.0.0.1:8450", "127.0.0.1:3140")
        else:
            assert after.policy_url == before.policy_url
    vault = next(source for source in copy.sources if source.kind == "vault")
    assert Path(vault.root).is_absolute() and Path(vault.root).is_dir()
    assert [w.id for w in copy.workflows] == [w.id for w in original.workflows]
    assert not target.with_name(target.name + ".tmp").exists()


def test_rewrite_keeps_public_addresses_and_absolute_roots(tmp_path):
    text = ('root = "/already/absolute"\nroot = "relative/vault"\n'
            'policy_url = "https://127.0.0.1:8450/p/codepilot/privacy"\n'
            'policy_url = "https://policies.example.com/p/codepilot/privacy"\n')
    out = local_registry.rewrite(text, tmp_path, 3143)
    assert 'root = "/already/absolute"' in out
    assert f'root = "{(tmp_path / "relative/vault").resolve()}"' in out
    assert 'policy_url = "https://127.0.0.1:3143/p/codepilot/privacy"' in out
    assert 'policy_url = "https://policies.example.com/p/codepilot/privacy"' in out


def test_paths_with_quotes_and_backslashes_stay_valid_toml(tmp_path):
    folder = tmp_path / 'odd "name" \\ here'
    out = local_registry.rewrite('root = "vault"\n', folder, 3143)
    import tomllib
    assert tomllib.loads(out)["root"] == str((folder / "vault").resolve())


@pytest.mark.parametrize("port", [0, 70000])
def test_invalid_policy_port_is_refused(tmp_path, port):
    with pytest.raises(ValueError):
        local_registry.write_local_registry(ROOT / "workspaces" / "sandbox.toml", tmp_path / "x.toml", port)


def test_command_line_reports_errors_without_a_traceback(tmp_path):
    result = subprocess.run([str(ROOT / ".venv" / "bin" / "python") if (ROOT / ".venv" / "bin" / "python").exists() else "python",
                             "-m", "scripts.local_registry", str(tmp_path / "missing.toml"), str(tmp_path / "out.toml"),
                             "--policy-port", "3140"], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode != 0
    assert "Could not write the local registry" in result.stderr
    assert "Traceback" not in result.stderr


# --------------------------------------------------------------------- end to end against a real server

MINIMAL_REGISTRY = """
[workspace]
id = "{workspace}"
name = "Provisioning test"
environment = "sandbox"

[rule]
id = "test-rule"
version = 1
summary = "test"

[rule.confidential]
training = ["PROHIBITED"]
retention_max_days = 30
sharing = ["NONE"]
human_review = ["NONE"]

[[actors]]
id = "ana"
name = "Ana"
"""


@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="needs TEST_DATABASE_URL (a role that may create roles and databases)")
def test_provisioning_without_docker_creates_an_isolated_workspace(tmp_path):
    import psycopg

    parts = urlsplit(os.environ["TEST_DATABASE_URL"])
    admin = parts._replace(scheme="postgresql", path="/postgres").geturl()
    workspace = "ptest" + secrets.token_hex(4)
    registry = tmp_path / f"{workspace}.toml"
    registry.write_text(MINIMAL_REGISTRY.format(workspace=workspace), encoding="utf-8")
    role = f"privora_{workspace}"
    try:
        provision_workspace.main([workspace, "--registry", str(registry), "--admin-url", admin, "--output-dir", str(tmp_path)])
        first = dotenv_values(tmp_path / f".env.{workspace}")
        tokens = dotenv_values(tmp_path / "secrets" / f"{workspace}-actors.env")
        assert set(tokens) == {"ana"} and len(tokens["ana"]) >= 32
        url = urlsplit(first["LIVE_DATABASE_URL"])
        assert (url.hostname, url.port, url.username, url.path) == (parts.hostname, parts.port or 5432, role, "/" + role)
        assert first["LIVE_REGISTRY"] == str(registry.resolve())
        # The workspace role can use its own database, and the migrations ran there.
        with psycopg.connect(first["LIVE_DATABASE_URL"].replace("postgresql+psycopg", "postgresql")) as connection:
            assert connection.execute("SELECT count(*) FROM alembic_version").fetchone()[0] == 1
        # Re-running keeps every secret and token.
        provision_workspace.main([workspace, "--registry", str(registry), "--admin-url", admin, "--output-dir", str(tmp_path)])
        assert dotenv_values(tmp_path / f".env.{workspace}") == first
        assert dotenv_values(tmp_path / "secrets" / f"{workspace}-actors.env") == tokens
    finally:
        with psycopg.connect(admin, autocommit=True) as connection:
            connection.execute(f"DROP DATABASE IF EXISTS {role} WITH (FORCE)")
            connection.execute(f"DROP ROLE IF EXISTS {role}")
