import type { Metadata } from "next";
import { GeistSans } from "geist/font/sans";
import { GeistMono } from "geist/font/mono";
import { THEME_SCRIPT } from "@/lib/theme-script";
import "./globals.css";

export const metadata: Metadata = {
  title: "Privora",
  description: "Policy-aware enforcement for AI-agent data transfers.",
};

export default function Layout({ children }: Readonly<{ children: React.ReactNode }>) {
  // The inline script sets data-theme and data-motion before the first paint, so a saved
  // dark theme never flashes light (see node_modules/next/dist/docs: preventing flash before hydration).
  return <html lang="en" data-theme="light" data-motion="full" suppressHydrationWarning className={GeistSans.variable + " " + GeistMono.variable}>
    <head><script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} /></head>
    <body>{children}</body>
  </html>;
}
