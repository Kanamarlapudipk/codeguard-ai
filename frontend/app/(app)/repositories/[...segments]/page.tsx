"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { endpoints } from "@/lib/api";
import { pullRequestHref } from "@/lib/pull-request-route";
import { parseRepositoryRouteSegments } from "@/lib/repository-route";
import type { PullRequest, Repository } from "@/lib/types";
import { EmptyState, ErrorState, Spinner } from "@/components/ui";

export default function RepositoryDetail() {
  const params = useParams<{ segments: string[] }>();
  const route = parseRepositoryRouteSegments(params.segments);
  const owner = route?.owner;
  const repoName = route?.repo;
  const [repo, setRepo] = useState<Repository | null>(null);
  const [prs, setPrs] = useState<PullRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [pullRequestError, setPullRequestError] = useState("");
  const [syncing, setSyncing] = useState(false);
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    setPullRequestError("");

    if (!owner || !repoName) {
      setRepo(null);
      setPrs([]);
      setError("Repository path is invalid");
      setLoading(false);
      return;
    }

    try {
      setRepo((await endpoints.repository(owner, repoName)) as Repository);
      try {
        setPrs((await endpoints.pullRequests(owner, repoName)) as PullRequest[]);
      } catch (requestError) {
        setPrs([]);
        setPullRequestError(
          requestError instanceof Error
            ? requestError.message
            : "Unable to load pull requests",
        );
      }
    } catch (requestError) {
      setRepo(null);
      setPrs([]);
      setError(
        requestError instanceof Error ? requestError.message : "Unable to load repository",
      );
    } finally {
      setLoading(false);
    }
  }, [owner, repoName]);

  useEffect(() => {
    void load();
  }, [load]);

  async function syncPullRequests() {
    if (!repo || !owner || !repoName) return;
    setSyncing(true);
    setNotice("");
    setPullRequestError("");
    try {
      const result = await endpoints.syncPullRequests(owner, repoName);
      setNotice(`${result.count} pull requests synchronized.`);
      await load();
    } catch (requestError) {
      setPullRequestError(
        requestError instanceof Error
          ? requestError.message
          : "Pull request synchronization failed",
      );
    } finally {
      setSyncing(false);
    }
  }

  return loading ? (
    <Spinner />
  ) : error ? (
    <ErrorState message={error} retry={load} />
  ) : (
    <>
      {repo && (
        <>
          <div className="mb-6 flex items-end justify-between gap-4">
            <div>
              <p className="text-sm text-slate-500">Repository</p>
              <h1 className="text-2xl font-bold">{repo.full_name || repo.name}</h1>
            </div>
            <button
              className="btn-primary"
              disabled={syncing}
              onClick={() => void syncPullRequests()}
            >
              {syncing ? "Syncing…" : "Sync pull requests"}
            </button>
          </div>
          {notice && (
            <div
              className="mb-4 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-300"
              role="status"
            >
              {notice}
            </div>
          )}
          <div className="card mb-6 grid gap-4 p-5 sm:grid-cols-3">
            <div>
              <p className="text-xs text-slate-500">Default branch</p>
              <p className="mt-1 font-medium">{repo.default_branch || "—"}</p>
            </div>
            <div>
              <p className="text-xs text-slate-500">Visibility</p>
              <p className="mt-1 font-medium">{repo.private ? "Private" : "Public"}</p>
            </div>
            {repo.html_url && (
              <a className="text-sm font-medium text-violet-600" href={repo.html_url} target="_blank" rel="noreferrer">
                Open on GitHub
              </a>
            )}
          </div>
        </>
      )}
      <h2 className="mb-3 font-semibold">Pull requests</h2>
      {pullRequestError ? (
        <ErrorState title="Unable to load pull requests" message={pullRequestError} retry={load} />
      ) : prs.length ? (
        <div className="card divide-y">
          {prs.map((pr) => {
            const href = pullRequestHref(repo?.full_name, pr.number);
            if (!href) return null;
            return (
              <Link
                className="block p-4 hover:bg-slate-50 dark:hover:bg-slate-800"
                href={href}
                key={pr.id}
              >
                <div className="flex justify-between">
                  <p className="font-medium">#{pr.number} {pr.title}</p>
                  <span className="text-xs text-slate-500">{pr.state || "unknown"}</span>
                </div>
              </Link>
            );
          })}
        </div>
      ) : (
        <EmptyState
          title="No pull requests"
          description="No pull requests are currently saved for this repository. Sync to fetch its authorized personal repository data."
        />
      )}
    </>
  );
}
