import { redirect } from "next/navigation";
import { WORKSPACES } from "@/lib/api";

export default function Home() {
  redirect(`/${WORKSPACES[0]?.id ?? "production"}`);
}
