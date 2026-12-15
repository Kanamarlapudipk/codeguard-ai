"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { endpoints } from "@/lib/api";

export default function SettingsPage() {
  const router=useRouter();
  const [health,setHealth]=useState("Checking");
  const [ready,setReady]=useState("Checking");
  const [loggingOut,setLoggingOut]=useState(false);
  async function logout() {
    setLoggingOut(true);
    try {
      await fetch("/backend/api/v1/auth/logout",{method:"POST",credentials:"include",headers:{"Content-Type":"application/json"},body:"{}"});
    } finally {
      router.push("/login");
    }
  }
  useEffect(()=>{void endpoints.health().then(v=>setHealth(v.status)).catch(()=>setHealth("Unavailable"));void endpoints.ready().then(v=>setReady(v.status)).catch(()=>setReady("Unavailable"))},[]);
  return <><div className="mb-6"><p className="text-sm text-slate-500">Workspace</p><h1 className="text-2xl font-bold">Settings</h1></div><div className="max-w-3xl space-y-4"><section className="card p-5"><h2 className="font-semibold">API status</h2><dl className="mt-4 grid gap-3 text-sm sm:grid-cols-2"><div><dt className="text-slate-500">Liveness</dt><dd className="mt-1 font-medium">{health}</dd></div><div><dt className="text-slate-500">Readiness</dt><dd className="mt-1 font-medium">{ready}</dd></div></dl></section><section className="card p-5"><h2 className="font-semibold">Notifications</h2><p className="mt-2 text-sm text-slate-500">Email notification delivery is unavailable until a notification provider is configured.</p><label className="mt-4 flex items-center gap-3 text-sm text-slate-400"><input type="checkbox" className="h-4 w-4" disabled /> Email review completion notifications</label></section><section className="card p-5"><h2 className="font-semibold">GitHub access</h2><p className="mt-2 text-sm text-slate-500">Manage authorization with the GitHub OAuth application.</p><div className="mt-4 flex gap-2"><a className="btn-secondary" href="/backend/api/v1/auth/github/login">Reconnect GitHub</a><button className="btn-secondary" disabled={loggingOut} onClick={()=>void logout()}>{loggingOut?"Signing out…":"Sign out"}</button></div></section></div></>;
}
