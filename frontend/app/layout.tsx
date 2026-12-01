import type { Metadata } from "next";
import { GeistMono } from "geist/font/mono";
import { GeistSans } from "geist/font/sans";
import { THEME_SCRIPT } from "@/lib/theme-script";
import "./globals.css";

export const metadata: Metadata = {
  title: "Privora",
  description: "Holds AI-agent transfers when a service's privacy terms stop meeting your rule.",
};

export default function Layout({ children }: Readonly<{ children: React.ReactNode }>) {
  // The inline script sets data-theme and data-motion before the first paint, so a saved
  // dark theme never flashes light (node_modules/next/dist/docs: preventing flash before hydration).
  return <html lang="en" data-theme="light" data-motion="full" suppressHydrationWarning className={`${GeistSans.variable} ${GeistMono.variable}`}>
    <head><script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} /></head>
    <body>{children}</body>
  </html>;
}
