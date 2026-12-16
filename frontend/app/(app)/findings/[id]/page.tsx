"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { endpoints } from "@/lib/api";
import { parseUuidRouteId } from "@/lib/repository-route";
import type { Finding } from "@/lib/types";
import { DiffViewer } from "@/components/diff-viewer";
import { ErrorState, Spinner } from "@/components/ui";

export default function FindingDetail() {
  const params=useParams<{id:string}>();
  const id=parseUuidRouteId(params.id);
  const [finding,setFinding]=useState<Finding|null>(null); const [loading,setLoading]=useState(true); const [error,setError]=useState("");
  useEffect(()=>{async function load(){setLoading(true);setError("");if(!id){setFinding(null);setError("Finding identifier is invalid");setLoading(false);return}try{setFinding(await endpoints.finding(id) as Finding)}catch(e){setError(e instanceof Error?e.message:"Unable to load finding")}finally{setLoading(false)}}void load()},[id]);
  return loading?<Spinner/>:error?<ErrorState message={error}/>:finding?<><div className="mb-6"><p className="text-sm text-slate-500">Finding</p><h1 className="text-2xl font-bold">{finding.title}</h1></div><div className="card p-5"><div className="flex flex-wrap gap-2 text-xs"><span className="rounded bg-slate-100 px-2 py-1 dark:bg-slate-800">{finding.severity||"info"}</span><span className="rounded bg-slate-100 px-2 py-1 dark:bg-slate-800">{finding.category||"Uncategorized"}</span>{finding.file_path&&<span className="rounded bg-slate-100 px-2 py-1 dark:bg-slate-800">{finding.file_path}{finding.line_number?`:${finding.line_number}`:""}</span>}</div>{(finding.description||finding.explanation)&&<p className="mt-4 text-sm">{finding.description||finding.explanation}</p>}<div className="mt-5"><DiffViewer diff={finding.diff} before={finding.before} after={finding.after}/></div>{finding.remediation&&<p className="mt-5 rounded-lg bg-violet-50 p-4 text-sm dark:bg-violet-950">{finding.remediation}</p>}</div></>:<ErrorState title="Finding unavailable" message="The finding endpoint did not return data."/>;
}
