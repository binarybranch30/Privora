"""The Production workspace's send path: its configuration, its documents and what the stand-in finds in them."""
import pytest

from privora.processors import run
from privora.registry import MAX_VAULT_BYTES, load_registry, vault_path, vault_root


@pytest.fixture(scope="module")
def registry():
    return load_registry("workspaces/production.toml")


def test_production_has_an_agent_that_can_send_to_a_registered_provider(registry):
    assert registry.workspace.environment == "production" and registry.workspace.auto_authorize is False
    agent = {actor.id for actor in registry.actors}
    assert "claude-code" in agent
    for workflow in registry.workflows:
        assert workflow.actor == "claude-code" and registry.provider(workflow.provider) is not None
    classes = {resource.classification for resource in registry.resources}
    assert classes == {"PUBLIC", "CONFIDENTIAL"}   # one of each lets the demo show allowed and held


def test_every_production_document_exists_and_fits(registry):
    for resource in registry.resources:
        path = vault_path(vault_root(registry, registry.source(resource.source)), resource.path)
        assert path.is_file() and 0 < path.stat().st_size <= MAX_VAULT_BYTES, resource.id


def test_the_stand_in_finds_the_planted_problems(registry):
    order = vault_path(vault_root(registry, registry.source("production-documents")), "engineering/order_service.py")
    rules = {finding["rule"] for finding in run("code_findings", order.read_text(encoding="utf-8"))["findings"]}
    assert {"hardcoded-secret", "sql-injection"} <= rules


@pytest.mark.parametrize(("line", "flagged"), [
    ('query = "SELECT id FROM customers WHERE email = \'" + email + "\'"', True),
    ('q = "SELECT * FROM t WHERE id = %s" % uid', True),
    ('q = f"DELETE FROM t WHERE id = {uid}"', True),
    ('q = "UPDATE users SET name = " + name', True),
    ('db.execute("INSERT INTO orders (a) VALUES (?)", (1,))', False),
    ('print("select an option")', False),
    ('message = "Update available" + version', False),
])
def test_sql_built_from_strings_is_flagged(line, flagged):
    rules = {finding["rule"] for finding in run("code_findings", line)["findings"]}
    assert ("sql-injection" in rules) is flagged
