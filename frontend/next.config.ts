// Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
import path from "path";
import type { NextConfig } from "next";

function resolveBackendOrigin(raw: string | undefined): string | null {
  if (raw === undefined || raw.trim() === "") {
    return null;
  }
  const candidate = raw.trim();
  let parsed: URL;
  try {
    parsed = new URL(candidate);
  } catch {
    throw new Error(
      "Invalid BL_BACKEND_ORIGIN: expected an absolute HTTPS origin without path or query."
    );
  }
  if (parsed.protocol !== "https:") {
    throw new Error("Invalid BL_BACKEND_ORIGIN: protocol must be 'https:'.");
  }
  if (!parsed.hostname || parsed.username || parsed.password) {
    throw new Error(
      "Invalid BL_BACKEND_ORIGIN: must specify a hostname without credentials."
    );
  }
  if (
    parsed.pathname !== "/" ||
    candidate.endsWith("/") ||
    parsed.search !== "" ||
    parsed.hash !== ""
  ) {
    throw new Error(
      "Invalid BL_BACKEND_ORIGIN: must not include a trailing slash, path, query, or fragment (example: https://api.example.com)."
    );
  }
  return parsed.origin;
}

const nextConfig: NextConfig = {
  reactStrictMode: true,
  outputFileTracingRoot: path.join(__dirname),
  async rewrites() {
    const backendOrigin = resolveBackendOrigin(process.env.BL_BACKEND_ORIGIN);
    if (!backendOrigin) {
      return [];
    }
    return [
      {
        source: "/api/:path*",
        destination: `${backendOrigin}/api/:path*`,
      },
    ];
  },
};

export default nextConfig;
