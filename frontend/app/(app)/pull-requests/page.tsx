"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { EmptyState, ErrorState, Spinner } from "@/components/ui";
import { endpoints } from "@/lib/api";
import { pullRequestHref } from "@/lib/pull-request-route";
import { parseRepositoryFullName } from "@/lib/repository-route";
import type { PullRequest, Repository } from "@/lib/types";

type ChangedFile = {
  path: string;
  lines: Array<{ content: string }>;
};

export default function PullRequestsPage() {
  const router = useRouter();
  const [items, setItems] = useState<PullRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [state, setState] = useState("all");
  const [repository, setRepository] = useState("all");
  const [starting, setStarting] = useState("");

  async function load() {
    setLoading(true);
    setError("");
    try {
      const repos = (await endpoints.repositories()) as Repository[];
      const batches = await Promise.all(
        repos.map(async (repo) => {
          const fullName = repo.full_name || repo.name;
          const route = parseRepositoryFullName(fullName);
          if (!route) return [];
          await endpoints.syncPullRequests(route.owner, route.repo);
          const prs = (await endpoints.pullRequests(
            route.owner,
            route.repo,
          )) as PullRequest[];
          return prs.map((pr) => ({ ...pr, repository_name: fullName }));
        }),
      );
      setItems(batches.flat());
    } catch (requestError) {
      setError(
        requestError instanceof Error ? requestError.message : "Unable to load pull requests",
      );
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function startReview(pr: PullRequest) {
    const repositoryRoute = parseRepositoryFullName(pr.repository_name);
    if (!repositoryRoute) {
      setError("Pull request repository path is invalid");
      return;
    }

    setStarting(pr.id);
    setError("");
    try {
      const files = (await endpoints.changedFiles(
        repositoryRoute.owner,
        repositoryRoute.repo,
        pr.number,
      )) as ChangedFile[];
      if (files.length === 0) {
        throw new Error("No changed files are available for this pull request");
      }
      const code = files
        .map((file) => `# ${file.path}\n${file.lines.map((line) => line.content).join("\n")}`)
        .join("\n\n");
      const result = await endpoints.createReview({
        repository_id: `${repositoryRoute.owner}/${repositoryRoute.repo}`,
        pull_request_id: String(pr.number),
        code,
        file_path: files[0]?.path,
        idempotency_key: `github-pr:${pr.repository_name}:${pr.number}`,
      });
      router.push(`/progress?review=${encodeURIComponent(result.review_id)}`);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to start AI review");
    } finally {
      setStarting("");
    }
  }

  const repositories = [
    ...new Set(items.map((pr) => pr.repository_name).filter((value): value is string => Boolean(value))),
  ].sort();
  const filtered = items.filter(
    (pr) =>
      (state === "all" || (pr.state || "").toLowerCase() === state) &&
      (repository === "all" || pr.repository_name === repository) &&
      `${pr.title || ""} ${pr.number}`.toLowerCase().includes(query.toLowerCase()),
  );

  return (
    <>
      <div className="mb-6">
        <p className="text-sm text-slate-500">Code review</p>
        <h1 className="text-2xl font-bold">Pull requests</h1>
      </div>
      <div className="mb-4 flex flex-wrap gap-3">
        <label className="sr-only" htmlFor="pr-search">Search pull requests</label>
        <input
          id="pr-search"
          className="input max-w-sm"
          placeholder="Search pull requests"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
        <select
          className="input w-36"
          aria-label="Filter pull request state"
          value={state}
          onChange={(event) => setState(event.target.value)}
        >
          <option value="all">All states</option>
          <option value="open">Open</option>
          <option value="closed">Closed</option>
        </select>
        <select
          className="input w-56"
          aria-label="Filter repository"
          value={repository}
          onChange={(event) => setRepository(event.target.value)}
        >
          <option value="all">All repositories</option>
          {repositories.map((name) => <option value={name} key={name}>{name}</option>)}
        </select>
      </div>
      {loading ? (
        <Spinner />
      ) : error ? (
        <ErrorState message={error} retry={load} />
      ) : filtered.length ? (
        <div className="card divide-y">
          {filtered.map((pr) => {
            const href = pullRequestHref(pr.repository_name, pr.number);
            if (!href) return null;
            return (
              <div
                className="flex items-center justify-between gap-4 p-4"
                key={`${pr.repository_name}-${pr.id}`}
              >
                <div>
                  <Link className="font-medium hover:text-violet-600" href={href}>
                    #{pr.number} {pr.title}
                  </Link>
                  <p className="mt-1 text-xs text-slate-500">
                    {pr.repository_name} · {pr.head_branch || "head"} → {pr.base_branch || "base"}
                  </p>
                </div>
                {pr.state === "open" && (
                  <button
                    className="btn-primary"
                    disabled={starting === pr.id}
                    onClick={() => void startReview(pr)}
                  >
                    {starting === pr.id ? "Starting…" : "Start AI review"}
                  </button>
                )}
              </div>
            );
          })}
        </div>
      ) : (
        <EmptyState
          title="No pull requests found"
          description="Pull requests will appear after repositories are synchronized."
        />
      )}
    </>
  );
}
