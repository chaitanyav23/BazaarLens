// Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
import type { ReactNode } from "react";

export const metadata = {
  title: "Bazaar Lens — Evidence-First Equity Research Prototype",
  description:
    "Document intelligence and factual equity research support for Indian listed corporations.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
