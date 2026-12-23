"use client";

import Link from "next/link";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { getSession, type SessionUser } from "@/lib/auth";
import { Spinner } from "@/components/ui";

type AuthContextValue = {
  status: "loading" | "authenticated" | "unauthenticated";
  user: SessionUser | null;
  refresh: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue>({
  status: "loading",
  user: null,
  refresh: async () => undefined,
});

export function useAuth() {
  return useContext(AuthContext);
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status,setStatus]=useState<AuthContextValue["status"]>("loading");
  const [user,setUser]=useState<SessionUser|null>(null);

  async function refresh() {
    setStatus("loading");
    try {
      const next = await getSession();
      setUser(next);
      setStatus("authenticated");
    } catch {
      setUser(null);
      setStatus("unauthenticated");
    }
  }

  useEffect(()=>{void refresh()},[]);

  return <AuthContext.Provider value={{status,user,refresh}}>{children}</AuthContext.Provider>;
}

export function SignInGate({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  if(status==="loading")return <div className="grid min-h-[70vh] place-items-center"><Spinner label="Checking GitHub session"/></div>;
  if(status==="unauthenticated")return (
    <div className="mx-auto flex min-h-[70vh] max-w-lg items-center">
      <div className="card w-full p-8 text-center">
        <div className="mx-auto w-fit rounded-full border border-slate-200 px-3 py-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500 dark:border-slate-800">
          GitHub not connected
        </div>
        <div className="mx-auto grid h-12 w-12 place-items-center rounded-xl bg-violet-50 text-violet-700 dark:bg-violet-950 dark:text-violet-300">
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"><path d="M12 2.5 19 5v6.2c0 4.5-2.9 8.2-7 10.3-4.1-2.1-7-5.8-7-10.3V5l7-2.5Z"/><path d="m8.5 12 2.2 2.2 4.8-5"/></svg>
        </div>
        <h1 className="mt-5 text-2xl font-semibold">Sign in with GitHub</h1>
        <p className="mx-auto mt-2 max-w-sm text-sm leading-6 text-slate-500">Repository, pull request and review data are private to your authenticated workspace.</p>
        <Link className="btn-primary mt-6" href="/login">Continue with GitHub</Link>
      </div>
    </div>
  );
  return <>{children}</>;
}
