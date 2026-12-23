"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { endpoints, ApiError } from "@/lib/api";
import type { Repository, Review } from "@/lib/types";
import { EmptyState, Spinner } from "@/components/ui";

export default function OverviewPage() {
  const [repos,setRepos]=useState<Repository[]>([]);
  const [reviews,setReviews]=useState<Review[]>([]);
  const [health,setHealth]=useState("Checking");
  const [error,setError]=useState("");
  const [loading,setLoading]=useState(true);
  const [unauthenticated,setUnauthenticated]=useState(false);

  const load=useCallback(async()=>{
    setLoading(true); setError(""); setUnauthenticated(false);
    try {
      const h=await endpoints.health();
      setHealth(h.status);
      const [r,rv]=await Promise.all([endpoints.repositories(),endpoints.reviews()]);
      setRepos(r as Repository[]);
      setReviews(rv as Review[]);
    } catch(e) {
      if(e instanceof ApiError && e.status===401){setUnauthenticated(true)}
      setError(e instanceof Error?e.message:"Unable to load workspace");
    } finally {setLoading(false)}
  },[]);

  useEffect(()=>{void load()},[load]);
  const completed=reviews.filter(r=>r.status==="completed");
  const scores=completed.map(r=>r.quality_score).filter((v):v is number=>typeof v==="number");
  const average=scores.length?Math.round(scores.reduce((a,b)=>a+b,0)/scores.length):null;
  const critical=reviews.reduce((count,review)=>count+(review.findings?.filter(f=>f.severity==="critical").length||0),0);
  const severityCounts=["critical","high","medium","low","info"].map(severity=>({
    severity,
    count:reviews.reduce((n,r)=>n+(r.findings?.filter(f=>f.severity===severity).length||0),0),
  }));

  if(loading)return <Spinner label="Loading workspace data"/>;

  if(unauthenticated)return (
    <div className="mx-auto flex min-h-[70vh] max-w-lg items-center">
      <div className="card w-full p-8 text-center">
        <div className="mx-auto grid h-12 w-12 place-items-center rounded-xl bg-violet-50 text-violet-700 dark:bg-violet-950 dark:text-violet-300">
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"><path d="M12 2.5 19 5v6.2c0 4.5-2.9 8.2-7 10.3-4.1-2.1-7-5.8-7-10.3V5l7-2.5Z"/><path d="m8.5 12 2.2 2.2 4.8-5"/></svg>
        </div>
        <h1 className="mt-5 text-2xl font-semibold">Sign in to open your workspace</h1>
        <p className="mt-2 text-sm leading-6 text-slate-500">Repository and review data are available only to authenticated workspace members.</p>
        <Link className="btn-primary mt-6" href="/login">Continue with GitHub</Link>
      </div>
    </div>
  );

  if(error)return (
    <div className="card p-6" role="alert"><h2 className="text-lg font-semibold">Unable to load workspace</h2><p className="mt-2 text-sm text-slate-500">{error}</p><button className="btn-secondary mt-5" onClick={()=>void load()}>Try again</button></div>
  );

  return (
    <>
      <div className="mb-7 flex items-end justify-between gap-4">
        <div><p className="text-xs font-semibold uppercase tracking-[0.16em] text-violet-600">Overview</p><h1 className="mt-2 text-3xl font-semibold tracking-tight">Review workspace</h1></div>
        <Link className="btn-primary" href="/repositories">Connect repository</Link>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {[
          ["Repositories",String(repos.length),"GitHub connections"],
          ["Reviews",String(reviews.length),"Stored review jobs"],
          ["Critical findings",String(critical),"Across review history"],
          ["Average quality",average===null?"—":String(average),"Completed reviews"],
        ].map(([label,value,detail])=>(
          <article key={label} className="card p-5">
            <p className="text-sm font-medium text-slate-500">{label}</p>
            <p className="mt-3 text-3xl font-semibold tracking-tight">{value}</p>
            <p className="mt-2 text-xs text-slate-400">{detail}</p>
          </article>
        ))}
      </div>

      <div className="mt-6 grid gap-6 xl:grid-cols-[1.55fr_0.75fr]">
        <section className="card overflow-hidden">
          <div className="flex items-center justify-between border-b px-5 py-4 dark:border-slate-800"><div><h2 className="font-semibold">Recent reviews</h2><p className="mt-1 text-xs text-slate-400">Actual persisted review history</p></div><Link className="text-xs font-semibold text-violet-600" href="/findings">View findings</Link></div>
          {reviews.length?(
            <div className="divide-y dark:divide-slate-800">
              {reviews.slice(0,6).map(review=>(
                <Link key={review.id} href={`/reviews/${review.id}`} className="flex items-center justify-between gap-4 px-5 py-4 hover:bg-slate-50 dark:hover:bg-slate-900/60">
                  <div className="min-w-0"><p className="truncate text-sm font-semibold">{review.title||`Review ${review.id.slice(0,8)}`}</p><p className="mt-1 text-xs text-slate-400">Status: {review.status||"unknown"}</p></div>
                  <div className="text-right"><p className="text-sm font-bold">{review.quality_score??"—"}</p><p className="text-[10px] text-slate-400">quality</p></div>
                </Link>
              ))}
            </div>
          ):<div className="p-5"><EmptyState title="No reviews yet" description="Start a review by selecting a connected repository pull request." action={<Link className="btn-secondary" href="/pull-requests">Browse pull requests</Link>} /></div>}
        </section>

        <section className="card p-5">
          <div><h2 className="font-semibold">Finding severity</h2><p className="mt-1 text-xs text-slate-400">Across stored review findings</p></div>
          {severityCounts.some(item=>item.count>0)?(
            <div className="mt-6 space-y-4">
              {severityCounts.map(item=>{
                const max=Math.max(...severityCounts.map(v=>v.count),1);
                return <div key={item.severity}><div className="mb-1.5 flex justify-between text-xs"><span className="capitalize text-slate-500">{item.severity}</span><span className="font-semibold">{item.count}</span></div><div className="h-2 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800"><div className="h-full rounded-full bg-violet-500" style={{width:`${(item.count/max)*100}%`}} /></div></div>;
              })}
            </div>
          ):<div className="mt-8 text-center"><p className="text-3xl font-semibold">—</p><p className="mt-2 text-xs text-slate-400">No finding data available</p></div>}
          <div className="mt-6 border-t pt-4 text-xs text-slate-400 dark:border-slate-800">API health: {health}</div>
        </section>
      </div>
    </>
  );
}
