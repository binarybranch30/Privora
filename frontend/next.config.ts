import type { NextConfig } from "next";

// Each workspace is a separate Privora instance on its own loopback port.
// PRIVORA_WORKSPACE_PORTS="sandbox=8002,production=8001"
function workspacePorts() {
  const pairs = (process.env.PRIVORA_WORKSPACE_PORTS ?? "sandbox=8002,production=8001").split(",").map(item => item.trim().split("="));
  return pairs.map(([id, port]) => {
    const number = Number(port);
    if (!/^[a-z][a-z0-9_]{1,30}$/.test(id ?? "") || !Number.isInteger(number) || number < 1024 || number > 65535) {
      throw new Error("Invalid PRIVORA_WORKSPACE_PORTS entry: " + id + "=" + port);
    }
    return { id, port: number };
  });
}

const config: NextConfig = {
  poweredByHeader: false,
  // Keep the dev badge off the rail's motion and theme controls.
  devIndicators: { position: "bottom-right" },
  async rewrites() {
    return workspacePorts().map(({ id, port }) => ({
      source: `/api/ws/${id}/:path*`, destination: `http://127.0.0.1:${port}/api/:path*`,
    }));
  },
};
export default config;
