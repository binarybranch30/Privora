import { Suspense } from "react";
import { RequestsPage } from "@/components/pages/requests";

export default function Page() {
  return <Suspense><RequestsPage /></Suspense>;
}
