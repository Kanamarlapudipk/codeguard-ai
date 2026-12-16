"use client";

import { useEffect, useState } from "react";
import { endpoints } from "@/lib/api";
import type { Review } from "@/lib/types";
import { exportJson, exportMarkdown } from "@/lib/export";
import { EmptyState, ErrorState, Spinner } from "@/components/ui";

export default function AnalyticsPage() {
  const [reviews,setReviews]=useState<Review[]>([]); const [loading,setLoading]=useState(true); const [error,setError]=useState("");
  async function load(){setLoading(true);setError("");try{setReviews((await endpoints.reviews()) as Review[])}catch(e){setError(e instanceof Error?e.message:"Unable to load analytics")}finally{setLoading(false)}}
  useEffect(()=>{void load()},[]);
  const duration=reviews.map(r=>r.duration_seconds).filter((v):v is number=>typeof v==="number");
  const avgDuration=duration.length?Math.round(duration.reduce((a,b)=>a+b,0)/duration.length):null;
  const tokens=reviews.reduce((n,r)=>n+(r.token_usage||0),0);
  const cost=reviews.reduce((n,r)=>n+(r.estimated_cost||0),0);
  function markdown(){exportMarkdown("CodeGuard Review Analytics",[...reviews.map(r=>({heading:r.title||r.id,body:`Status: ${r.status||"unknown"}\n\nQuality score: ${r.quality_score??"N/A"}\n\nDuration: ${r.duration_seconds??"N/A"} seconds\n\nToken usage: ${r.token_usage??"N/A"}\n\nEstimated cost: ${r.estimated_cost??"N/A"}`}))])}
  return (
    <>
      <div className="mb-7 flex flex-wrap items-end justify-between gap-4">
        <div><p className="text-xs font-semibold uppercase tracking-[0.16em] text-violet-600">Reporting</p><h1 className="mt-2 text-3xl font-semibold tracking-tight">Analytics</h1></div>
        <div className="flex gap-2"><button className="btn-secondary" onClick={()=>exportJson(reviews)}>Export JSON</button><button className="btn-secondary" onClick={markdown}>Export Markdown</button></div>
      </div>
      {loading?<Spinner/>:error?<ErrorState message={error} retry={load}/>:(
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {[["Review history",reviews.length],["Average duration",avgDuration===null?"—":`${avgDuration}s`],["LLM tokens",tokens],["Estimated cost",cost?`$${cost.toFixed(4)}`:"—"]].map(([label,value])=><article className="card p-5" key={String(label)}><p className="text-sm text-slate-500">{label}</p><p className="mt-3 text-2xl font-semibold">{String(value)}</p></article>)}
          </div>
          <section className="mt-6 card overflow-hidden">
            <div className="flex items-center justify-between border-b px-5 py-4 dark:border-slate-800"><div><h2 className="font-semibold">Review history</h2><p className="mt-1 text-xs text-slate-400">Stored review records</p></div></div>
            {reviews.length?(
              <div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead className="bg-slate-50 text-xs text-slate-500 dark:bg-slate-900"><tr><th className="px-5 py-3">Review</th><th className="px-5 py-3">Status</th><th className="px-5 py-3">Quality</th><th className="px-5 py-3">Duration</th><th className="px-5 py-3">Tokens</th><th className="px-5 py-3">Cost</th></tr></thead><tbody>{reviews.map(r=><tr className="border-t dark:border-slate-800" key={r.id}><td className="px-5 py-4 font-medium">{r.title||r.id}</td><td className="px-5 py-4"><span className="rounded-full bg-slate-100 px-2 py-1 text-xs dark:bg-slate-800">{r.status||"—"}</span></td><td className="px-5 py-4">{r.quality_score??"—"}</td><td className="px-5 py-4">{r.duration_seconds??"—"}</td><td className="px-5 py-4">{r.token_usage??"—"}</td><td className="px-5 py-4">{r.estimated_cost===undefined?"—":`$${r.estimated_cost.toFixed(4)}`}</td></tr>)}</tbody></table></div>
            ):<div className="p-5"><EmptyState title="No analytics data" description="Completed review data is required to build analytics." /></div>}
          </section>
        </>
      )}
    </>
  );
}
