"use client";

import { Suspense, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { getSession } from "@/lib/auth";

function Callback() {
  const router = useRouter();
  const [error,setError]=useState("");
  useEffect(()=>{void getSession().then(()=>router.replace("/overview")).catch(()=>setError("GitHub sign-in could not establish a secure session."))},[router]);
  return <main className="grid min-h-screen place-items-center p-5">{error?<p className="text-red-600" role="alert">{error}</p>:<p role="status">Completing sign-in…</p>}</main>;
}

export default function AuthCallbackPage() {
  return <Suspense fallback={<main className="grid min-h-screen place-items-center p-5" role="status">Completing sign-in…</main>}><Callback /></Suspense>;
}
