"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { endpoints } from "@/lib/api";
import type { PullRequest } from "@/lib/types";
import { EmptyState, ErrorState, Spinner } from "@/components/ui";

export default function PullRequestDetail({ params }: { params: { id: string } }) {
  const router=useRouter();
  const [pr,setPr]=useState<PullRequest|null>(null); const [loading,setLoading]=useState(true); const [error,setError]=useState("");
  const [starting,setStarting]=useState(false);
  const [files,setFiles]=useState<Array<{path:string;lines:Array<{content:string}>}>>([]);
  const load=useCallback(async()=>{
    setLoading(true); setError("");
    try {
      const decoded=decodeURIComponent(params.id);
      const parts=decoded.split("/");
      const number=Number(parts.pop());
      const repoName=parts.pop();
      const owner=parts.pop();
      if(!owner||!repoName||!Number.isInteger(number))throw new Error("Invalid pull request route");
      const files=await endpoints.changedFiles(owner,repoName,number) as Array<{path:string;lines:Array<{content:string}>}>;
      setFiles(files);
      setPr({
        id:String(number),
        number,
        title:`${repoName} pull request #${number}`,
        repository_name:`${owner}/${repoName}`,
        state:"open",
        head_branch: "changed files",
        base_branch: String(files.length),
      });
    }catch(e){setError(e instanceof Error?e.message:"Unable to load pull request")}
    finally{setLoading(false)}
  },[params.id]);
  useEffect(()=>{void load()},[load]);
  async function startReview(){
    if(!pr)return;
    setStarting(true);
    const code=files.map(file=>`# ${file.path}\n${file.lines.map(line=>line.content).join("\n")}`).join("\n\n");
    try{
      const result=await endpoints.createReview({
        repository_id:pr.repository_name||"",
        pull_request_id:String(pr.number),
        code,
        file_path:files[0]?.path,
      });
      router.push(`/progress?review=${encodeURIComponent(result.review_id)}`);
    }catch(e){setError(e instanceof Error?e.message:"Unable to start review")}
    finally{setStarting(false)}
  }
  return loading?<Spinner/>:error?<ErrorState message={error} retry={load}/>:pr?<><div className="mb-6 flex items-end justify-between"><div><p className="text-sm text-slate-500">Pull request #{pr.number}</p><h1 className="text-2xl font-bold">{pr.title}</h1></div><button className="btn-primary" disabled={starting} onClick={()=>void startReview()}>{starting?"Starting…":"Start review"}</button></div><div className="card p-5"><p className="text-sm text-slate-500">Changed files</p><p className="mt-1 font-medium">{files.length} files ready for analysis</p></div></>:<EmptyState title="Pull request unavailable" description="The API did not return this pull request." />;
}
