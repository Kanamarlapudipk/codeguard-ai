"use client";

import Link from "next/link";
import { useState } from "react";
import { api, endpoints } from "@/lib/api";

export default function LoginPage() {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function githubLogin() {
    setBusy(true);
    setError("");
    try {
      const result = await api<{ authorization_url: string }>(endpoints.githubLogin);
      window.location.assign(result.authorization_url);
    } catch (e) {
      if (e instanceof Error && e.message.includes("not configured")) {
        setError("GitHub OAuth is not configured yet. Add the OAuth application credentials to the backend environment.");
      } else {
        setError(e instanceof Error ? e.message : "GitHub sign-in is unavailable");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="grid min-h-screen place-items-center p-5">
      <div className="card w-full max-w-md p-6">
        <Link href="/" className="font-bold">CodeGuard AI</Link>
        <h1 className="mt-6 text-2xl font-bold">Sign in</h1>
        {error && <p className="mt-4 text-sm text-red-600" role="alert">{error}</p>}
        <button
          className="btn-primary mt-6 w-full"
          type="button"
          onClick={githubLogin}
          disabled={busy}
        >
          {busy ? "Connecting…" : "Continue with GitHub"}
        </button>
        <p className="mt-5 text-center text-sm text-slate-500">
          Accounts are created or updated using your GitHub profile.
        </p>
      </div>
    </main>
  );
}
