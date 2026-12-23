"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { endpoints } from "@/lib/api";
import type { Finding, Review } from "@/lib/types";
import { EmptyState, ErrorState, Spinner } from "@/components/ui";

export default function FindingsPage() {
  const [findings,setFindings]=useState<Finding[]>([]); const [loading,setLoading]=useState(true); const [error,setError]=useState(""); const [severity,setSeverity]=useState("all");
  async function load(){setLoading(true);setError("");try{const reviews=(await endpoints.reviews()) as Review[];const groups=await Promise.all(reviews.map(r=>endpoints.findings(r.id).catch(()=>[])));setFindings(groups.flat() as Finding[])}catch(e){setError(e instanceof Error?e.message:"Unable to load findings")}finally{setLoading(false)}}
  useEffect(()=>{void load()},[]);
  const filtered=findings.filter(f=>severity==="all"||(f.severity||"info")===severity);
  return <><div className="mb-6"><p className="text-sm text-slate-500">Review results</p><h1 className="text-2xl font-bold">Findings</h1></div><div className="mb-4"><select className="input w-44" aria-label="Filter by severity" value={severity} onChange={e=>setSeverity(e.target.value)}><option value="all">All severities</option><option value="critical">Critical</option><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option><option value="info">Info</option></select></div>{loading?<Spinner/>:error?<ErrorState message={error} retry={load}/>:filtered.length?<div className="card divide-y">{filtered.map(f=><Link className="block p-4 hover:bg-slate-50 dark:hover:bg-slate-800" href={`/findings/${f.id}`} key={f.id}><div className="flex justify-between gap-3"><p className="font-medium">{f.title}</p><span className="text-xs font-bold uppercase">{f.severity||"info"}</span></div><p className="mt-1 text-xs text-slate-500">{f.file_path||"Unknown file"} · {f.category||"Uncategorized"} · {typeof f.confidence==="number"?`${Math.round(f.confidence*100)}% confidence`:"Confidence unavailable"}</p></Link>)}</div>:<EmptyState title="No findings" description="There are no findings matching this filter." />}</>;
}
