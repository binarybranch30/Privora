"""The soak test's database checks must catch the failures they claim to look for."""
import sqlite3
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config

from scripts import soak_test

NOW = "2026-12-01 10:00:00"
LATER = "2026-12-01 10:01:00"


@pytest.fixture
def stack(tmp_path):
    path = tmp_path / "soak.db"
    config = Config("alembic.ini")
    config.attributes["database_url"] = f"sqlite:///{path.as_posix()}"
    command.upgrade(config, "head")

    def query(sql, *params):
        with sqlite3.connect(path) as connection:
            return connection.execute(sql, params).fetchall()

    fake = SimpleNamespace(args=SimpleNamespace(rate=1), query=query, path=path)
    task(fake, "t1", "DELIVERED", "POLICY_REQUIREMENTS_MET", events=["QUEUED", "RUNNING", "DELIVERED"], receipt=True)
    task(fake, "t2", "INTERRUPTED", "DELIVERY_OUTCOME_UNKNOWN", events=["QUEUED", "RUNNING", "INTERRUPTED"], at=LATER)
    return fake


def task(stack, task_id, status, reason, *, events=(), receipt=False, at=NOW):
    with sqlite3.connect(stack.path) as connection:
        connection.execute("INSERT INTO tasks (id, actor_id, client_task_id, workflow_id, resource_id, provider_id, classification, "
                           "status, reason, attempts, created_at, updated_at) VALUES (?, 'riya', ?, 'wf', 'doc', 'codepilot', "
                           "'CONFIDENTIAL', ?, ?, 0, ?, ?)", (task_id, task_id, status, reason, at, at))
        for event in events:
            connection.execute("INSERT INTO task_events (task_id, at, status) VALUES (?, ?, ?)", (task_id, at, event))
        if receipt:
            connection.execute("INSERT INTO analyzer_receipts (request_id, received_at, byte_count) VALUES (?, ?, 10)", (task_id, at))


def failed(stack):
    checks, _ = soak_test.verify(stack)
    return {name for name, ok, _ in checks if not ok}


def test_a_clean_run_passes(stack):
    assert failed(stack) == set()


def test_a_second_delivery_of_the_same_task_is_caught(stack):
    with sqlite3.connect(stack.path) as connection:
        connection.execute("INSERT INTO task_events (task_id, at, status) VALUES ('t1', ?, 'DELIVERED')", (LATER,))
    assert "at most one DELIVERED event per task" in failed(stack)


def test_a_receipt_for_work_that_was_not_delivered_is_caught(stack):
    task(stack, "t3", "WAITING_POLICY", "POLICY_CONFLICTS_WITH_RULE", receipt=True)
    assert {"no receipt for a task that was not delivered", "nothing still held after the last revert"} <= failed(stack)


def test_a_delivery_without_its_receipt_is_caught(stack):
    task(stack, "t3", "DELIVERED", "PUBLIC_TRANSFER_ALLOWED")
    assert "every delivered task has its receipt" in failed(stack)


def test_resending_an_interrupted_task_is_caught(stack):
    with sqlite3.connect(stack.path) as connection:
        connection.execute("INSERT INTO task_events (task_id, at, status) VALUES ('t2', ?, 'RUNNING')", (LATER,))
    assert "interrupted tasks were never resent" in failed(stack)


def test_work_left_running_or_held_without_a_reason_is_caught(stack):
    task(stack, "t3", "RUNNING", None)
    task(stack, "t4", "WAITING_POLICY", None)
    assert {"no task left queued or running", "every task is final or held with a reason"} <= failed(stack)


def test_a_slow_workload_is_reported(stack):
    stack.args.rate = 240
    assert "the workload ran at no less than half the requested rate" in failed(stack)


@pytest.mark.parametrize("argv", [[], ["--admin-url", "postgresql://x@127.0.0.1/postgres", "--rate", "0"],
                                  ["--admin-url", "postgresql://x@127.0.0.1/postgres", "--change-every", "5"],
                                  ["--admin-url", "postgresql://x@127.0.0.1/postgres", "--site-port", "3146"]])
def test_bad_settings_are_refused_before_anything_starts(argv, monkeypatch):
    monkeypatch.delenv("PRIVORA_DATABASE_ADMIN_URL", raising=False)
    with pytest.raises(SystemExit) as raised:
        soak_test.main(argv)
    assert raised.value.code == 2
