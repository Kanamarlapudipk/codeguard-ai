"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { endpoints } from "@/lib/api";
import { parseUuidRouteId } from "@/lib/repository-route";
import type { Finding, Review } from "@/lib/types";
import { DiffViewer } from "@/components/diff-viewer";
import { EmptyState, ErrorState, Spinner } from "@/components/ui";

export default function ReviewDetail(){
  const routeParams=useParams<{id:string}>();
  const id=parseUuidRouteId(routeParams.id);
  const [review,setReview]=useState<Review|null>(null);
  const [findings,setFindings]=useState<Finding[]>([]);
  const [loading,setLoading]=useState(true);
  const [error,setError]=useState("");
  const load=useCallback(async()=>{
    setLoading(true);setError("");
    if(!id){setReview(null);setFindings([]);setError("Review identifier is invalid");setLoading(false);return}
    try{
      const [r,f]=await Promise.all([endpoints.review(id),endpoints.findings(id)]);
      setReview(r as Review);setFindings(f as Finding[]);
    }catch(e){setError(e instanceof Error?e.message:"Unable to load review")}
    finally{setLoading(false)}
  },[id]);
  useEffect(()=>{void load()},[load]);

  if(loading)return <Spinner label="Loading review"/>;
  if(error)return <ErrorState message={error} retry={load}/>;

  return (
    <>
      <div className="mb-7 flex flex-wrap items-end justify-between gap-4">
        <div><p className="text-xs font-semibold uppercase tracking-[0.16em] text-violet-600">AI review</p><h1 className="mt-2 max-w-3xl text-3xl font-semibold tracking-tight">{review?.title||`Review ${id?.slice(0,8)}`}</h1></div>
        {review&&<span className="rounded-full border px-3 py-1.5 text-xs font-semibold capitalize">{review.status||"unknown"}</span>}
      </div>
      {review&&(
        <div className="mb-6 grid gap-4 sm:grid-cols-3">
          {[["Quality score",review.quality_score??"—"],["Status",review.status||"unknown"],["Findings",findings.length]].map(([label,value])=>(
            <article className="card p-5" key={String(label)}><p className="text-xs font-medium uppercase tracking-wider text-slate-400">{label}</p><p className="mt-3 text-2xl font-semibold capitalize">{String(value)}</p></article>
          ))}
        </div>
      )}
      <div className="grid gap-6 xl:grid-cols-[1fr_280px]">
        <section>
          <div className="mb-3 flex items-center justify-between"><h2 className="font-semibold">Findings</h2><span className="text-xs text-slate-400">{findings.length} total</span></div>
          {findings.length?(
            <div className="space-y-3">{findings.map(f=>(
              <details className="card group" key={f.id}>
                <summary className="cursor-pointer list-none px-5 py-4">
                  <div className="flex items-center gap-3">
                    <span className={`rounded-md px-2 py-1 text-[10px] font-bold uppercase ${f.severity==="critical"||f.severity==="high"?"bg-red-50 text-red-700 dark:bg-red-950 dark:text-red-300":"bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300"}`}>{f.severity||"info"}</span>
                    <div className="min-w-0 flex-1"><p className="truncate font-semibold">{f.title}</p><p className="mt-1 text-xs text-slate-400">{f.file_path||"File not specified"} · {f.category||"Uncategorized"}</p></div>
                    <svg className="h-4 w-4 text-slate-400 transition group-open:rotate-180" viewBox="0 0 20 20" fill="none" stroke="currentColor"><path d="m5 7.5 5 5 5-5"/></svg>
                  </div>
                </summary>
                <div className="border-t px-5 py-5 dark:border-slate-800">
                  {f.explanation&&<p className="text-sm leading-6 text-slate-600 dark:text-slate-300">{f.explanation}</p>}
                  <DiffViewer diff={f.diff} before={f.before} after={f.after}/>
                  {f.remediation&&<div className="mt-4 rounded-xl bg-violet-50 p-4 text-sm dark:bg-violet-950/40"><strong className="text-violet-700 dark:text-violet-300">Remediation</strong><p className="mt-1 text-slate-600 dark:text-slate-300">{f.remediation}</p></div>}
                </div>
              </details>
            ))}</div>
          ):<EmptyState title="No findings" description="No findings have been stored for this review." />}
        </section>
        <aside className="space-y-4">
          <section className="card p-5"><p className="text-xs font-semibold uppercase tracking-wider text-slate-400">Confidence</p><p className="mt-3 text-2xl font-semibold">{findings.length?`${Math.round(findings.reduce((sum,f)=>sum+(typeof f.confidence==="number"?f.confidence:0),0)/findings.length)}%`:"—"}</p><p className="mt-2 text-xs text-slate-400">Average stored finding confidence</p></section>
          <section className="card p-5"><p className="text-xs font-semibold uppercase tracking-wider text-slate-400">Agent coverage</p><div className="mt-4 space-y-2">{["Security","Bug","Quality","Performance","Tests","Docs"].map(agent=><div key={agent} className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2 text-xs dark:bg-slate-900"><span>{agent}</span><span className="h-1.5 w-1.5 rounded-full bg-violet-500"/></div>)}</div></section>
        </aside>
      </div>
    </>
  );
}
