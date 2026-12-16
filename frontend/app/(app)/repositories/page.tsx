"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { endpoints } from "@/lib/api";
import { repositoryHref } from "@/lib/repository-route";
import type { Repository } from "@/lib/types";
import { EmptyState, ErrorState, Spinner } from "@/components/ui";

export default function RepositoriesPage() {
  const [items,setItems]=useState<Repository[]>([]); const [loading,setLoading]=useState(true); const [error,setError]=useState(""); const [query,setQuery]=useState("");
  const [syncing,setSyncing]=useState(false); const [notice,setNotice]=useState("");
  async function load(){setLoading(true);setError("");try{setItems((await endpoints.repositories()) as Repository[])}catch(e){setError(e instanceof Error?e.message:"Unable to load repositories")}finally{setLoading(false)}}
  async function sync(){setSyncing(true);setNotice("");setError("");try{const result=await endpoints.syncRepositories();setNotice(`${result.personal_repository_count} personal repositories found; ${result.created} added, ${result.updated} updated.`);await load()}catch(e){setError(e instanceof Error?e.message:"Repository synchronization failed")}finally{setSyncing(false)}}
  useEffect(()=>{void load()},[]);
  const filtered=items.filter(r=>`${r.name||""} ${r.full_name||""}`.toLowerCase().includes(query.toLowerCase()));
  return <><div className="mb-6 flex items-end justify-between gap-3"><div><p className="text-sm text-slate-500">GitHub</p><h1 className="text-2xl font-bold">Repositories</h1></div><button className="btn-primary" onClick={()=>void sync()} disabled={syncing}>{syncing?"Syncing…":"Sync repositories"}</button></div>{notice&&<div className="mb-4 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-300" role="status">{notice}</div>}<div className="mb-4"><label className="sr-only" htmlFor="repo-search">Search repositories</label><input id="repo-search" className="input max-w-md" placeholder="Search repositories" value={query} onChange={e=>setQuery(e.target.value)} /></div>{loading?<Spinner/>:error?<ErrorState message={error} retry={load}/>:filtered.length?<div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{filtered.map(r=>{const fullName=r.full_name||r.name;const href=repositoryHref(fullName);if(!href)return null;return <Link className="card p-5 hover:border-violet-300" href={href} key={r.id||fullName}><div className="flex items-start justify-between"><div><h2 className="font-semibold">{fullName}</h2><p className="mt-1 text-xs text-slate-500">{r.default_branch||"default branch unavailable"}</p></div>{r.private&&<span className="rounded bg-slate-100 px-2 py-1 text-xs dark:bg-slate-800">Private</span>}</div></Link>})}</div>:<EmptyState title="No personal repositories synchronized" description={items.length?"No repositories match your search.":"Use Sync repositories to import repositories personally owned by your GitHub account."} />}</>;
}
