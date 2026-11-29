// Loopback-only presentation sign-in. The workspace's admin secret stays on the server;
// the browser receives the same short-lived session cookie a normal sign-in would give.
// Enabled only when NEXT_PUBLIC_PRIVORA_LOCAL_SESSION=1 and the request comes from the
// configured 127.0.0.1 origin.

export async function POST(request: Request, context: { params: Promise<{ workspace: string }> }) {
  const { workspace } = await context.params;
  const origin = process.env.PRIVORA_LOCAL_ORIGIN;
  const ports = Object.fromEntries((process.env.PRIVORA_WORKSPACE_PORTS ?? "sandbox=8002,production=8001").split(",").map(item => item.trim().split("=")));
  const secret = process.env[`PRIVORA_${workspace.toUpperCase()}_ADMIN_SECRET`];
  if (process.env.NEXT_PUBLIC_PRIVORA_LOCAL_SESSION !== "1" || !origin || !secret || !/^[a-z][a-z0-9_]{1,30}$/.test(workspace) || !ports[workspace]) {
    return Response.json({ error: "Local sign-in is disabled for this workspace." }, { status: 404 });
  }
  if (!/^http:\/\/127\.0\.0\.1:\d{1,5}$/.test(origin)
      || request.headers.get("host") !== origin.slice("http://".length)
      || request.headers.get("origin") !== origin
      || request.headers.get("sec-fetch-site") !== "same-origin"
      || request.headers.get("x-privora-local-session") !== "1") {
    return Response.json({ error: "Local sign-in requires the configured loopback origin." }, { status: 403 });
  }
  try {
    const response = await fetch(`http://127.0.0.1:${Number(ports[workspace])}/api/session`, {
      method: "POST", headers: { "Content-Type": "application/json", "X-Privora-Live": "1" },
      body: JSON.stringify({ secret }), cache: "no-store", signal: AbortSignal.timeout(3000),
    });
    const cookie = response.headers.get("set-cookie");
    if (response.ok && cookie) return Response.json({ authenticated: true }, { headers: { "Set-Cookie": cookie, "Cache-Control": "no-store" } });
  } catch {
    // The workspace may still be starting.
  }
  return Response.json({ error: "Could not open a local session. Is the workspace running?" }, { status: 503 });
}
