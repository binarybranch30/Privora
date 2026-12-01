// Starts a complete, throwaway Privora stack for the end-to-end suite and tears it down afterwards:
//   3130  Next dashboard (production build in .next-e2e)
//   3131  Privora instance for the `e2e` workspace (its own database and role, privora_e2e)
//   3132  Policy Sandbox site (own certificate, own SQLite file, random passcode)
//   +     the Northstar workload, an ordinary MCP client
// It never touches the live demo stack (3000, 8001, 8002, 8450), `.env.*` or `secrets/`.

import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { randomBytes } from "node:crypto";
import { cpSync, existsSync, mkdirSync, mkdtempSync, openSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createConnection } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

export const PORTS = { dashboard: 3130, privora: 3131, site: 3132 } as const;
const FRONTEND = resolve(__dirname, "..");
const ROOT = resolve(FRONTEND, "..");

function python() {
  if (process.env.E2E_PYTHON) return process.env.E2E_PYTHON;
  const unix = join(ROOT, ".venv", "bin", "python");
  return existsSync(unix) ? unix : join(ROOT, ".venv", "Scripts", "python.exe");
}

function portOpen(port: number) {
  return new Promise<boolean>(done => {
    const socket = createConnection({ host: "127.0.0.1", port });
    socket.once("connect", () => { socket.destroy(); done(true); });
    socket.once("error", () => done(false));
  });
}

async function waitFor(name: string, check: () => Promise<boolean>, child: ChildProcess, log: string, seconds: number) {
  const deadline = Date.now() + seconds * 1000;
  while (Date.now() < deadline) {
    if (child.exitCode !== null) break;
    if (await check().catch(() => false)) return;
    await new Promise(next => setTimeout(next, 400));
  }
  const tail = existsSync(log) ? readFileSync(log, "utf8").split("\n").slice(-30).join("\n") : "(no log)";
  throw new Error(`${name} did not start (exit ${child.exitCode}). Last lines of its log:\n${tail}`);
}

export default async function globalSetup() {
  for (const [name, port] of Object.entries(PORTS)) {
    if (await portOpen(port)) throw new Error(`Port ${port} (${name}) is already in use. The e2e suite only uses 3130–3139; stop whatever is there.`);
  }
  const dir = mkdtempSync(join(tmpdir(), "privora-e2e-"));
  const children: ChildProcess[] = [];
  const logs = join(dir, "logs");
  mkdirSync(logs);

  const start = (name: string, command: string, args: string[], env: Record<string, string>, cwd = ROOT) => {
    const log = join(logs, `${name}.log`);
    const out = openSync(log, "a");
    const child = spawn(command, args, { cwd, env: { ...process.env, ...env }, stdio: ["ignore", out, out], detached: process.platform !== "win32" });
    children.push(child);
    return { child, log };
  };

  const stop = () => {
    for (const child of children.reverse()) {
      if (child.exitCode !== null || child.pid === undefined) continue;
      try { if (process.platform === "win32") child.kill(); else process.kill(-child.pid, "SIGTERM"); } catch { /* already gone */ }
    }
  };

  const teardown = async () => {
    stop();
    await new Promise(next => setTimeout(next, 1500));
    for (const child of children) {
      if (child.exitCode === null && child.pid !== undefined) {
        try { if (process.platform === "win32") child.kill("SIGKILL"); else process.kill(-child.pid, "SIGKILL"); } catch { /* gone */ }
      }
    }
    // Keep the components' logs next to the test results (CI uploads them on failure).
    try { cpSync(logs, join(FRONTEND, "test-results", "stack-logs"), { recursive: true }); } catch { /* nothing to keep */ }
    try { execFileSync(python(), [join(FRONTEND, "e2e", "stack.py"), "down", dir], { cwd: ROOT, stdio: "pipe" }); }
    catch (error) { console.warn("Could not drop the e2e database:", (error as Error).message); }
    rmSync(dir, { recursive: true, force: true });
  };

  try {
    const raw = execFileSync(python(), [join(FRONTEND, "e2e", "stack.py"), "up", dir, "--site-port", String(PORTS.site)],
      { cwd: ROOT, stdio: ["ignore", "pipe", "inherit"] }).toString();
    const info = JSON.parse(raw.trim().split("\n").pop() ?? "{}") as { env: string; tokens: string; cert: string; key: string; admin_secret: string };
    const passcode = randomBytes(12).toString("hex");

    const site = start("policy-site", python(), ["-m", "uvicorn", "policy_site.app:app", "--host", "127.0.0.1", "--port", String(PORTS.site),
      "--ssl-certfile", info.cert, "--ssl-keyfile", info.key], { POLICY_SITE_PASSCODE: passcode, POLICY_SITE_DB: join(dir, "policy-site.db") });
    await waitFor("policy site", () => portOpen(PORTS.site), site.child, site.log, 60);

    const privora = start("privora", python(), ["-m", "uvicorn", "privora.app:app_factory", "--factory", "--host", "127.0.0.1", "--port", String(PORTS.privora)],
      { PRIVORA_LIVE_CONFIG: info.env, PRIVORA_POLICY_SITE: "" });
    await waitFor("Privora", async () => (await fetch(`http://127.0.0.1:${PORTS.privora}/api/health`)).ok, privora.child, privora.log, 90);

    start("workload", python(), ["-m", "privora.workload", "--url", `http://127.0.0.1:${PORTS.privora}/mcp/`, "--tokens", info.tokens], {});

    const nextEnv = {
      NEXT_PUBLIC_PRIVORA_WORKSPACES: "e2e:Northstar Sandbox (e2e)", PRIVORA_WORKSPACE_PORTS: `e2e=${PORTS.privora}`,
      NEXT_PUBLIC_PRIVORA_LOCAL_SESSION: "1", PRIVORA_LOCAL_ORIGIN: `http://127.0.0.1:${PORTS.dashboard}`,
      PRIVORA_E2E_ADMIN_SECRET: info.admin_secret, PRIVORA_NEXT_DIST_DIR: ".next-e2e", NEXT_TELEMETRY_DISABLED: "1",
    };
    const next = join(FRONTEND, "node_modules", "next", "dist", "bin", "next");
    if (process.env.E2E_SKIP_BUILD !== "1") {
      const build = start("dashboard-build", process.execPath, [next, "build"], nextEnv, FRONTEND);
      const code = await new Promise<number | null>(done => build.child.once("exit", done));
      if (code !== 0) throw new Error(`The dashboard build failed:\n${readFileSync(build.log, "utf8").split("\n").slice(-40).join("\n")}`);
    }
    const dashboard = start("dashboard", process.execPath, [next, "start", "--hostname", "127.0.0.1", "--port", String(PORTS.dashboard)], nextEnv, FRONTEND);
    await waitFor("dashboard", async () => (await fetch(`http://127.0.0.1:${PORTS.dashboard}/`)).ok, dashboard.child, dashboard.log, 90);

    // Tests read these; the admin secret is not passed on.
    const state = { dir, passcode, sitePid: site.child.pid, sitePort: PORTS.site };
    writeFileSync(join(dir, "state.json"), JSON.stringify(state));
    process.env.E2E_STATE = join(dir, "state.json");
  } catch (error) {
    await teardown();
    throw error;
  }
  return teardown;
}
