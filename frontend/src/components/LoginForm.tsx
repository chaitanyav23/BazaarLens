// Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"use client";

import { useState, type FormEvent } from "react";
import { ApiClientError, login } from "@/lib/api";
import type { AuthUser } from "@/lib/types";

interface LoginFormProps {
  onSuccess: (user: AuthUser) => void;
}

export function LoginForm({ onSuccess }: LoginFormProps) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const res = await login(username.trim(), password);
      setPassword("");
      onSuccess(res.user);
    } catch (err) {
      if (err instanceof ApiClientError) {
        setError(err.message);
      } else {
        setError("Unable to sign in. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="login-shell">
      <div className="login-card">
        <div>
          <span className="badge badge-calc" style={{ marginBottom: "0.5rem" }}>
            Evidence-First Equity Research
          </span>
          <h1 style={{ margin: "0.25rem 0 0.25rem", fontSize: "1.45rem" }}>
            Bazaar Lens
          </h1>
          <p style={{ margin: 0, fontSize: "0.86rem", color: "var(--text-muted)" }}>
            Sign in with your authorised account to access filings, deterministic
            calculations, and evidence-grounded research briefs.
          </p>
        </div>

        {error && (
          <div className="banner banner-err" role="alert">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: "0.85rem" }}>
          <div className="field-group">
            <label htmlFor="bl-username">Username</label>
            <input
              id="bl-username"
              className="input"
              type="text"
              autoComplete="username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              required
              minLength={3}
              disabled={submitting}
            />
          </div>

          <div className="field-group">
            <label htmlFor="bl-password">Password</label>
            <input
              id="bl-password"
              className="input"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              disabled={submitting}
            />
          </div>

          <button type="submit" className="btn btn-primary" disabled={submitting}>
            {submitting ? "Signing in…" : "Sign in"}
          </button>
        </form>

        <p style={{ margin: 0, fontSize: "0.74rem", color: "var(--text-muted)" }}>
          Research support only — not personalised investment advice or trade
          recommendations. Accounts are provisioned locally via operator CLI.
        </p>
      </div>
    </div>
  );
}
