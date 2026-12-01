import { notFound } from "next/navigation";
import { WORKSPACES } from "@/lib/api";
import { Shell } from "@/components/shell";
import { WorkspaceProvider } from "@/lib/workspace";

export default async function WorkspaceLayout({ children, params }: { children: React.ReactNode; params: Promise<{ ws: string }> }) {
  const { ws } = await params;
  if (!WORKSPACES.some(item => item.id === ws)) notFound();
  return <WorkspaceProvider workspace={ws}><Shell>{children}</Shell></WorkspaceProvider>;
}
