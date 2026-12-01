"""Load and restart soak test: the Sandbox workload under policy edits and hard restarts.

    PRIVORA_DATABASE_ADMIN_URL=postgresql://postgres@127.0.0.1:5432/postgres \\
        python -m scripts.soak_test --minutes 30 --rate 120 --change-every 120 --restarts 2

Runs its own copy of everything on its own ports, so it never touches a running stack:
- a throwaway workspace `soak` (database and role privora_soak, recreated at the start and dropped at
  the end unless --keep) on the PostgreSQL server named by the admin URL;
- its own Policy Sandbox site (own SQLite file, own certificate, random passcode) on --site-port;
- one Privora instance on --instance-port, from a copy of workspaces/sandbox.toml that points at that site;
- the Northstar workload (the ordinary MCP client) at --rate tasks per minute.

Every --change-every seconds it publishes a change that breaks the rule on one service (training, retention,
sharing, unclear wording in turn) and reverts it halfway through the interval. --restarts times, in the middle
of a broken interval (while work is held), it kills the instance's whole process group with SIGKILL and
starts it again. At the end it stops the workload, lets the queue drain and checks, from the database:

- no duplicate deliveries: at most one DELIVERED event per task, exactly one receipt per delivered task,
  no receipt for a task that wasn't delivered, and interrupted tasks were never resent;
- every task is final, or still held with a reason (none left queued or running);
- held work was released after every revert (and the hold was seen before it).

It writes soak-report.json and soak-report.md in the work folder and exits 1 if any check fails.
"""
import argparse
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx

ROOT = Path(__file__).resolve().parent.parent
WORKSPACE = "soak"
FINAL = ("DELIVERED", "BLOCKED", "EXPIRED", "INTERRUPTED", "FAILED", "CANCELLED")
PROVIDERS = ["codepilot", "financeparse", "supportflow", "docmind"]
BREAKS = [
    ("training", "We may use customer content to train and improve our AI models."),
    ("retention", "We retain customer content for 365 days."),
    ("sharing", "We may share customer content with our marketing partners."),
    ("unclear", "We may keep some customer information for an extended period."),
]


def log(message):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {message}", flush=True)


@dataclass
class Cycle:
    index: int
    provider: str
    kind: str
    broken_at: float = 0.0
    reverted_at: float = 0.0
    max_held: int = 0
    released_after: float | None = None
    restart_during: bool = False
    errors: list = field(default_factory=list)


class Stack:
    """The soak test's own policy site, Privora instance and workload, all children of this process."""

    def __init__(self, args, work):
        self.args, self.work = args, work
        self.python = sys.executable
        self.passcode = secrets.token_urlsafe(18)
        self.instance = self.site = self.workload = None
        self.restarts = 0
        self.killed_mid_delivery = 0

    # ----------------------------------------------------------------- setup
    def prepare(self):
        from scripts import local_registry, provision_workspace

        log(f"Work folder: {self.work}")
        subprocess.run([self.python, "-m", "scripts.make_dev_cert", str(self.work / "site")], cwd=ROOT, check=True,
                       capture_output=True)
        text = local_registry.rewrite((ROOT / "workspaces" / "sandbox.toml").read_text(encoding="utf-8"),
                                      ROOT / "workspaces", self.args.site_port)
        text, count = re.subn(r'(?m)^(\[workspace\]\s*\nid\s*=\s*)"sandbox"', rf'\1"{WORKSPACE}"', text)
        if count != 1:
            raise SystemExit("Could not rename the workspace in the registry copy")
        registry = self.work / f"{WORKSPACE}.toml"
        registry.write_text(text, encoding="utf-8")
        self.reset_database()
        provision_workspace.main([WORKSPACE, "--registry", str(registry), "--admin-url", self.args.admin_url,
                                  "--output-dir", str(self.work), "--fixture-ca", str(self.work / "site.crt")])
        from dotenv import dotenv_values
        self.env = dotenv_values(self.work / f".env.{WORKSPACE}")
        self.database_url = self.env["LIVE_DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")

    def admin_connection(self):
        import psycopg
        parts = urlsplit(self.args.admin_url)
        return psycopg.connect(parts._replace(scheme="postgresql").geturl(), autocommit=True, connect_timeout=10)

    def reset_database(self):
        with self.admin_connection() as connection:
            connection.execute(f"DROP DATABASE IF EXISTS privora_{WORKSPACE} WITH (FORCE)")

    def drop_database(self):
        with self.admin_connection() as connection:
            connection.execute(f"DROP DATABASE IF EXISTS privora_{WORKSPACE} WITH (FORCE)")
            connection.execute(f"DROP ROLE IF EXISTS privora_{WORKSPACE}")

    def spawn(self, name, argv, env=None):
        output = (self.work / f"{name}.log").open("ab")
        return subprocess.Popen(argv, cwd=ROOT, stdout=output, stderr=subprocess.STDOUT, start_new_session=True,
                                env={**os.environ, **(env or {})})

    def wait_port(self, port, process, seconds=90):
        import socket
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise SystemExit(f"A component exited during startup (port {port}); see the logs in {self.work}")
            with socket.socket() as probe:
                probe.settimeout(1)
                if probe.connect_ex(("127.0.0.1", port)) == 0:
                    return
            time.sleep(0.3)
        raise SystemExit(f"Nothing answered on port {port} within {seconds} s")

    def start_site(self):
        self.site = self.spawn("policy-site", [
            self.python, "-m", "uvicorn", "policy_site.app:app", "--host", "127.0.0.1", "--port", str(self.args.site_port),
            "--ssl-certfile", str(self.work / "site.crt"), "--ssl-keyfile", str(self.work / "site.key"), "--log-level", "warning",
        ], {"POLICY_SITE_PASSCODE": self.passcode, "POLICY_SITE_DB": str(self.work / "policy-site.db"),
            "POLICY_SITE_JUDGE_SESSIONS": "0"})  # one automated editor, no judges: publishes without a base revision
        self.wait_port(self.args.site_port, self.site)
        self.editor = httpx.Client(base_url=f"https://127.0.0.1:{self.args.site_port}", verify=str(self.work / "site.crt"),
                                   trust_env=False, timeout=20, follow_redirects=False)
        response = self.editor.post("/login", data={"passcode": self.passcode, "next": "/"})
        if response.status_code != 303 or "policy_editor" not in self.editor.cookies:
            raise SystemExit(f"Could not sign in to the soak test's policy site (HTTP {response.status_code})")

    def start_instance(self):
        self.instance = self.spawn("instance", [
            self.python, "-m", "uvicorn", "privora.app:app_factory", "--factory", "--host", "127.0.0.1",
            "--port", str(self.args.instance_port), "--log-level", "warning",
        ], {"PRIVORA_LIVE_CONFIG": str(self.work / f".env.{WORKSPACE}")})
        self.wait_port(self.args.instance_port, self.instance)
        if getattr(self, "api", None) is not None:
            self.api.close()
        self.api = httpx.Client(base_url=f"http://127.0.0.1:{self.args.instance_port}", headers={"X-Privora-Live": "1"},
                                trust_env=False, timeout=30)
        response = self.api.post("/api/session", json={"secret": self.env["LIVE_ADMIN_SECRET"]})
        response.raise_for_status()
        # The cookie is scoped to the dashboard's proxy path; send it on every call to the instance directly.
        self.api.headers["Cookie"] = response.headers["set-cookie"].split(";", 1)[0]

    def start_workload(self):
        self.workload = self.spawn("workload", [
            self.python, "-m", "privora.workload", "--url", f"http://127.0.0.1:{self.args.instance_port}/mcp/",
            "--tokens", str(self.work / "secrets" / f"{WORKSPACE}-actors.env"),
        ])

    def kill_instance(self):
        """A crash, not a shutdown: SIGKILL the instance and every receiver and vault process it started."""
        os.killpg(self.instance.pid, signal.SIGKILL)
        self.instance.wait(timeout=10)
        self.restarts += 1

    def stop(self):
        for process in (self.workload, self.instance, self.site):
            if process and process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                    process.wait(timeout=10)
                except (ProcessLookupError, subprocess.TimeoutExpired):
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass

    # ----------------------------------------------------------------- actions
    def break_terms(self, provider, sentence):
        baseline = (ROOT / "policy_site" / "baselines" / f"{provider}.md").read_text(encoding="utf-8")
        response = self.editor.post(f"/edit/{provider}/publish", data={
            "content": baseline.rstrip() + "\n\n## Soak test change\n\n" + sentence + "\n", "note": "soak test"})
        if response.status_code != 303:
            raise RuntimeError(f"Publishing on {provider} failed with HTTP {response.status_code}")

    def revert_terms(self, provider):
        response = self.editor.post(f"/edit/{provider}/revert")
        if response.status_code != 303:
            raise RuntimeError(f"Reverting {provider} failed with HTTP {response.status_code}")

    def workload_session(self, active):
        response = (self.api.post("/api/workload/session", json={"rate_per_min": self.args.rate}) if active
                    else self.api.delete("/api/workload/session"))
        response.raise_for_status()

    # ----------------------------------------------------------------- reading the database
    def query(self, sql, *params):
        import psycopg
        with psycopg.connect(self.database_url, connect_timeout=10) as connection:
            return connection.execute(sql, params).fetchall()

    def held(self):
        return dict(self.query("SELECT provider_id, count(*) FROM tasks WHERE status = 'WAITING_POLICY' GROUP BY provider_id"))

    def unsettled(self):
        return self.query("SELECT count(*) FROM tasks WHERE status IN ('QUEUED', 'RUNNING')")[0][0]


def run(args):
    work = Path(args.workdir).resolve() if args.workdir else Path(tempfile.mkdtemp(prefix="privora-soak-"))
    work.mkdir(parents=True, exist_ok=True)
    stack = Stack(args, work)
    started = time.monotonic()
    cycles, samples, failures = [], [], []
    try:
        stack.prepare()
        stack.start_site()
        stack.start_instance()
        stack.start_workload()
        time.sleep(3)
        stack.workload_session(True)
        log(f"Workload started at {args.rate} tasks per minute; instance on :{args.instance_port}, site on :{args.site_port}")

        duration = args.minutes * 60
        warmup = min(30, args.change_every / 2)
        count = max(1, int((duration - warmup) // args.change_every))
        for index in range(count):
            kind, _ = BREAKS[index % len(BREAKS)]
            cycles.append(Cycle(index, PROVIDERS[index % len(PROVIDERS)], kind))
        restart_cycles = {round((i + 1) * count / (args.restarts + 1)) for i in range(args.restarts)} if args.restarts else set()
        restart_cycles = {min(count - 1, max(0, value)) for value in restart_cycles}
        while len(restart_cycles) < min(args.restarts, count):  # few cycles: spread restarts over what exists
            restart_cycles.add(len(restart_cycles))
        for index in restart_cycles:
            cycles[index].restart_during = True

        base = time.monotonic() + warmup
        for cycle in cycles:
            begin = base + cycle.index * args.change_every
            half = args.change_every / 2
            sample_until(stack, begin, samples)
            sentence = dict(BREAKS)[cycle.kind]
            stack.break_terms(cycle.provider, sentence)
            cycle.broken_at = time.monotonic() - started
            log(f"Cycle {cycle.index + 1}/{len(cycles)}: {cycle.provider} now says ({cycle.kind}) \"{sentence}\"")
            if cycle.restart_during:
                sample_until(stack, begin + half / 2, samples, cycle)
                held_before = stack.held().get(cycle.provider, 0)
                # Aim the crash at a delivery in flight, so recovery of an uncertain delivery is exercised.
                running, waited = 0, time.monotonic() + 15
                while time.monotonic() < waited and not running:
                    running = stack.query("SELECT count(*) FROM tasks WHERE status = 'RUNNING'")[0][0]
                    if not running:
                        time.sleep(0.05)
                log(f"  killing the instance with SIGKILL ({held_before} {cycle.provider} tasks held, {running} mid-delivery)")
                stack.kill_instance()
                stack.killed_mid_delivery += running
                time.sleep(3)
                stack.start_instance()
                log(f"  instance restarted ({stack.restarts} so far)")
            sample_until(stack, begin + half, samples, cycle)
            if cycle.max_held == 0:
                cycle.errors.append("no work was held while the terms broke the rule")
            stack.revert_terms(cycle.provider)
            cycle.reverted_at = time.monotonic() - started
            reverted = time.monotonic()
            deadline = reverted + args.release_timeout
            while time.monotonic() < deadline:
                if stack.held().get(cycle.provider, 0) == 0:
                    cycle.released_after = round(time.monotonic() - reverted, 1)
                    break
                time.sleep(1)
            if cycle.released_after is None:
                cycle.errors.append(f"held work was not released within {args.release_timeout} s of the revert")
            log(f"  reverted; held peaked at {cycle.max_held}, released after "
                f"{cycle.released_after if cycle.released_after is not None else 'NEVER'} s")
        sample_until(stack, started + duration, samples)

        stack.workload_session(False)
        log("Workload stopped; letting the queue drain")
        deadline = time.monotonic() + args.drain_timeout
        while time.monotonic() < deadline and (stack.unsettled() or sum(stack.held().values())):
            time.sleep(2)
        time.sleep(3)
        checks, totals = verify(stack)
        failures = [f"cycle {c.index + 1} ({c.provider}, {c.kind}): {error}" for c in cycles for error in c.errors]
        failures += [name for name, ok, _ in checks if not ok]
    except BaseException as error:  # noqa: BLE001 - report what happened, then clean up
        failures.append(f"run aborted: {type(error).__name__}: {error}")
        checks, totals = [], {}
        if isinstance(error, KeyboardInterrupt):
            log("Interrupted")
    finally:
        stack.stop()

    report = {
        "started": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "settings": {"minutes": args.minutes, "rate_per_min": args.rate, "change_every_s": args.change_every,
                     "restarts_planned": args.restarts},
        "elapsed_s": round(time.monotonic() - started),
        "restarts": stack.restarts,
        "running_at_kill": stack.killed_mid_delivery,
        "totals": totals,
        "cycles": [c.__dict__ | {"broken_at": round(c.broken_at), "reverted_at": round(c.reverted_at)} for c in cycles],
        "checks": [{"check": name, "ok": ok, "detail": detail} for name, ok, detail in checks],
        "failures": failures,
        "passed": not failures,
    }
    (work / "soak-report.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    (work / "soak-report.md").write_text(markdown(report), encoding="utf-8")
    print(markdown(report))
    if not args.keep:
        try:
            stack.drop_database()
        except Exception as error:  # noqa: BLE001
            log(f"Could not drop privora_{WORKSPACE}: {type(error).__name__}")
    log(f"Report and logs: {work}")
    return 0 if report["passed"] else 1


def sample_until(stack, until, samples, cycle=None):
    while True:
        try:
            held = stack.held()
        except Exception:  # noqa: BLE001 - the database can be briefly busy; try again
            held = None
        if held is not None:
            samples.append((round(time.monotonic()), held))
            if cycle:
                cycle.max_held = max(cycle.max_held, held.get(cycle.provider, 0))
        remaining = until - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(2, remaining))


def verify(stack):
    q = stack.query
    statuses = dict(q("SELECT status, count(*) FROM tasks GROUP BY status"))
    total = sum(statuses.values())
    first, last = (value if value is None or isinstance(value, datetime) else datetime.fromisoformat(str(value))
                   for value in q("SELECT min(created_at), max(created_at) FROM tasks")[0])
    minutes = max((last - first).total_seconds() / 60, 1 / 60) if first and last else 1
    checks = []

    def check(name, rows, detail=""):
        checks.append((name, not rows, detail or (f"{len(rows)} found, e.g. {rows[:3]}" if rows else "none")))

    check("at most one DELIVERED event per task",
          q("SELECT task_id, count(*) FROM task_events WHERE status = 'DELIVERED' GROUP BY task_id HAVING count(*) > 1"))
    check("every delivered task has its receipt",
          q("SELECT t.id FROM tasks t LEFT JOIN analyzer_receipts r ON r.request_id = t.id "
            "WHERE t.status = 'DELIVERED' AND r.request_id IS NULL"))
    check("no receipt for a task that was not delivered",
          q("SELECT r.request_id, t.status FROM analyzer_receipts r LEFT JOIN tasks t ON t.id = r.request_id "
            "WHERE t.id IS NULL OR t.status <> 'DELIVERED'"))
    check("interrupted tasks were never resent",
          q("SELECT e.task_id FROM task_events e JOIN task_events i ON i.task_id = e.task_id AND i.status = 'INTERRUPTED' "
            "WHERE e.id > i.id AND e.status IN ('RUNNING', 'DELIVERED')"))
    check("no task left queued or running",
          q("SELECT id, status FROM tasks WHERE status IN ('QUEUED', 'RUNNING')"))
    check("every task is final or held with a reason",
          q(f"SELECT id, status, reason FROM tasks WHERE NOT (status IN ({', '.join(repr(s) for s in FINAL)}) "
            "OR (status = 'WAITING_POLICY' AND reason IS NOT NULL AND reason <> ''))"))
    check("nothing still held after the last revert",
          q("SELECT id, provider_id, reason FROM tasks WHERE status = 'WAITING_POLICY'"))
    check("no task failed", q("SELECT id, reason FROM tasks WHERE status = 'FAILED'"))
    expected = stack.args.rate * 0.5
    rate = total / minutes
    checks.append(("the workload ran at no less than half the requested rate", rate >= expected,
                   f"{rate:.0f} tasks per minute over {minutes:.1f} minutes (requested {stack.args.rate})"))
    reasons = {f"{status}/{reason}": n for status, reason, n in
               q("SELECT status, coalesce(reason, ''), count(*) FROM tasks GROUP BY status, reason ORDER BY 3 DESC")}
    totals = {
        "tasks": total, "by_status": statuses, "by_status_and_reason": reasons,
        "receipts": q("SELECT count(*) FROM analyzer_receipts")[0][0],
        "held_events": q("SELECT count(*) FROM task_events WHERE status = 'WAITING_POLICY'")[0][0],
        "tasks_ever_held": q("SELECT count(DISTINCT task_id) FROM task_events WHERE status = 'WAITING_POLICY'")[0][0],
        "policy_versions": q("SELECT count(*) FROM policy_versions")[0][0],
        "tasks_per_minute": round(rate),
    }
    return checks, totals


def markdown(report):
    lines = [f"# Soak test: {'PASSED' if report['passed'] else 'FAILED'}", "",
             f"- Settings: {report['settings']}", f"- Elapsed: {report['elapsed_s']} s, restarts: {report['restarts']}, "
             f"tasks mid-delivery when killed: {report.get('running_at_kill', 0)}",
             f"- Totals: {json.dumps(report['totals'], default=str)}", "", "| Check | Result | Detail |", "| --- | --- | --- |"]
    lines += [f"| {c['check']} | {'ok' if c['ok'] else 'FAILED'} | {c['detail']} |" for c in report["checks"]]
    lines += ["", "| Cycle | Service | Change | Restart during | Peak held | Released after revert (s) | Errors |",
              "| --- | --- | --- | --- | --- | --- | --- |"]
    lines += [f"| {c['index'] + 1} | {c['provider']} | {c['kind']} | {'yes' if c['restart_during'] else ''} | {c['max_held']} | "
              f"{c['released_after'] if c['released_after'] is not None else 'never'} | {'; '.join(c['errors'])} |"
              for c in report["cycles"]]
    if report["failures"]:
        lines += ["", "Failures:"] + [f"- {item}" for item in report["failures"]]
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--minutes", type=float, default=30)
    parser.add_argument("--rate", type=int, default=120, help="Tasks per minute (1-240)")
    parser.add_argument("--change-every", type=float, default=120, help="Seconds between policy changes")
    parser.add_argument("--restarts", type=int, default=2)
    parser.add_argument("--admin-url", default=os.environ.get("PRIVORA_DATABASE_ADMIN_URL", ""),
                        help="PostgreSQL role that may create roles and databases (default: $PRIVORA_DATABASE_ADMIN_URL)")
    parser.add_argument("--site-port", type=int, default=3145)
    parser.add_argument("--instance-port", type=int, default=3146)
    parser.add_argument("--release-timeout", type=float, default=90)
    parser.add_argument("--drain-timeout", type=float, default=180)
    parser.add_argument("--workdir", help="Default: a new temporary folder")
    parser.add_argument("--keep", action="store_true", help="Keep the privora_soak database afterwards")
    args = parser.parse_args(argv)
    if not args.admin_url:
        parser.error("--admin-url (or PRIVORA_DATABASE_ADMIN_URL) is required")
    if not 1 <= args.rate <= 240:
        parser.error("--rate must be between 1 and 240")
    if args.change_every < 20 or args.minutes * 60 < args.change_every + 30:
        parser.error("--change-every must be at least 20 s and fit in the run at least once")
    if args.restarts < 0 or args.site_port == args.instance_port:
        parser.error("check --restarts and the ports")
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
