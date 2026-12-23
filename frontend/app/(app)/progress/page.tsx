"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { endpoints } from "@/lib/api";
import type { Review } from "@/lib/types";
import { EmptyState, ErrorState, Spinner } from "@/components/ui";

const phases=["Queued","Fetching context","Running agents","Validating findings","Completed"];

export default function ProgressPage() {
  const [reviews,setReviews]=useState<Review[]>([]);
  const [loading,setLoading]=useState(true);
  const [error,setError]=useState("");
  const [selected,setSelected]=useState("");
  const sourceRef=useRef<EventSource|null>(null);
  const load=useCallback(async()=>{
    setLoading(true); setError("");
    try {
      const list=(await endpoints.reviews()) as Review[];
      setReviews(list);
      if(!selected&&list.length)setSelected(list[0].id);
    } catch(e){setError(e instanceof Error?e.message:"Unable to load review progress")}
    finally{setLoading(false)}
  },[selected]);

  useEffect(()=>{void load();const timer=setInterval(()=>void load(),15000);return()=>{clearInterval(timer);sourceRef.current?.close()}},[load]);
  useEffect(()=>{
    sourceRef.current?.close();
    if(!selected)return;
    const source=new EventSource(`/backend/api/v1/reviews/${encodeURIComponent(selected)}/events`,{withCredentials:true});
    source.onmessage=()=>void load();
    source.onerror=()=>source.close();
    sourceRef.current=source;
    return()=>source.close();
  },[selected,load]);

  const active=reviews.find(r=>r.id===selected);
  return (
    <>
      <div className="mb-7 flex items-end justify-between gap-4">
        <div><p className="text-xs font-semibold uppercase tracking-[0.16em] text-violet-600">Live execution</p><h1 className="mt-2 text-3xl font-semibold tracking-tight">Review progress</h1></div>
        {active&&active.status!=="completed"&&active.status!=="cancelled"&&<button className="btn-secondary" onClick={()=>void fetch(`/backend/api/v1/reviews/${encodeURIComponent(active.id)}/cancel`,{method:"POST",credentials:"include"})}>Cancel review</button>}
      </div>
      {loading?<Spinner/>:error?<ErrorState message={error} retry={load}/>:active?(
        <div className="grid gap-6 xl:grid-cols-[240px_1fr]">
          <section className="card p-4">
            <label className="label" htmlFor="review-select">Review</label>
            <select id="review-select" className="input" value={selected} onChange={e=>setSelected(e.target.value)}>
              {reviews.map(r=><option value={r.id} key={r.id}>{r.title||r.id.slice(0,8)}</option>)}
            </select>
            <div className="mt-5 border-t pt-5 dark:border-slate-800">
              <p className="text-xs text-slate-400">Current status</p>
              <p className="mt-2 font-semibold capitalize">{active.status||"unknown"}</p>
              {active.quality_score!==undefined&&<p className="mt-4 text-xs text-slate-400">Quality score <span className="ml-2 text-sm font-semibold text-slate-900 dark:text-white">{active.quality_score}</span></p>}
            </div>
          </section>
          <section className="card p-6">
            <div className="flex items-center justify-between"><div><h2 className="font-semibold">Execution timeline</h2><p className="mt-1 text-xs text-slate-400">Runtime state is updated while the worker executes</p></div><span className="rounded-full bg-violet-50 px-3 py-1.5 text-xs font-semibold text-violet-700 dark:bg-violet-950 dark:text-violet-300">{active.status||"unknown"}</span></div>
            <ol className="mt-8 grid gap-3 md:grid-cols-5" aria-label="Review progress timeline">
              {phases.map((phase,index)=>{
                const completed=active.status==="completed"||active.status==="failed"||index<2;
                return <li key={phase}><div className={`h-1.5 rounded-full ${completed?"bg-violet-500":"bg-slate-100 dark:bg-slate-800"}`} /><div className="mt-3 flex items-start gap-2"><span className={`grid h-7 w-7 shrink-0 place-items-center rounded-full text-[10px] font-bold ${completed?"bg-violet-600 text-white":"bg-slate-100 text-slate-400 dark:bg-slate-800"}`}>{index+1}</span><span className="pt-1 text-xs font-medium">{phase}</span></div></li>;
              })}
            </ol>
            {active.status==="failed"&&<p className="mt-6 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700 dark:border-red-950 dark:bg-red-950/40 dark:text-red-300" role="alert">The review failed. Check worker logs or retry the review.</p>}
          </section>
        </div>
      ):<EmptyState title="No active reviews" description="Start a review from a pull request to monitor agent execution." />}
    </>
  );
}
