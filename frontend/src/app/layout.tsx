// Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
import type { ReactNode } from "react";
import "./globals.css";

export const metadata = {
  title: "Bazaar Lens — Evidence-First Equity Research",
  description:
    "Authenticated evidence-first equity research workspace for Indian listed corporations.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
