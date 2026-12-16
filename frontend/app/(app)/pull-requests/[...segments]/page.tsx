"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { EmptyState, ErrorState, Spinner } from "@/components/ui";
import { endpoints } from "@/lib/api";
import { parsePullRequestRouteSegments } from "@/lib/pull-request-route";

type ChangedFile = {
  path: string;
  lines: Array<{ content: string }>;
};

export default function PullRequestDetail() {
  const params = useParams<{ segments: string[] }>();
  const route = parsePullRequestRouteSegments(params.segments);
  const owner = route?.owner;
  const repo = route?.repo;
  const number = route?.number;
  const router = useRouter();
  const [files, setFiles] = useState<ChangedFile[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [starting, setStarting] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");

    if (!owner || !repo || !number) {
      setFiles([]);
      setError("Pull request path is invalid");
      setLoading(false);
      return;
    }

    try {
      setFiles((await endpoints.changedFiles(owner, repo, number)) as ChangedFile[]);
    } catch (requestError) {
      setFiles([]);
      setError(
        requestError instanceof Error ? requestError.message : "Unable to load pull request",
      );
    } finally {
      setLoading(false);
    }
  }, [owner, repo, number]);

  useEffect(() => {
    void load();
  }, [load]);

  async function startReview() {
    if (!owner || !repo || !number || files.length === 0) return;
    setStarting(true);
    setError("");
    const repositoryName = `${owner}/${repo}`;
    const code = files
      .map((file) => `# ${file.path}\n${file.lines.map((line) => line.content).join("\n")}`)
      .join("\n\n");

    try {
      const result = await endpoints.createReview({
        repository_id: repositoryName,
        pull_request_id: String(number),
        code,
        file_path: files[0]?.path,
        idempotency_key: `github-pr:${repositoryName}:${number}`,
      });
      router.push(`/progress?review=${encodeURIComponent(result.review_id)}`);
    } catch (requestError) {
      setError(
        requestError instanceof Error ? requestError.message : "Unable to start AI review",
      );
    } finally {
      setStarting(false);
    }
  }

  if (loading) return <Spinner label="Loading pull request" />;
  if (error) return <ErrorState message={error} retry={load} />;
  if (!route) {
    return (
      <ErrorState
        message="Pull request path is invalid"
        retry={load}
      />
    );
  }
  if (files.length === 0) {
    return (
      <>
        <div className="mb-6">
          <p className="text-sm text-slate-500">{owner}/{repo}</p>
          <h1 className="text-2xl font-bold">Pull request #{number}</h1>
        </div>
        <EmptyState
          title="No changed files"
          description="This pull request has no files available for review."
        />
      </>
    );
  }

  return (
    <>
      <div className="mb-6 flex items-end justify-between gap-4">
        <div>
          <p className="text-sm text-slate-500">{owner}/{repo}</p>
          <h1 className="text-2xl font-bold">Pull request #{number}</h1>
        </div>
        <button
          className="btn-primary"
          disabled={starting}
          onClick={() => void startReview()}
        >
          {starting ? "Starting…" : "Start AI review"}
        </button>
      </div>
      <div className="card divide-y">
        {files.map((file) => (
          <div className="p-4" key={file.path}>
            <p className="font-medium">{file.path}</p>
            <p className="mt-1 text-xs text-slate-500">{file.lines.length} changed lines</p>
          </div>
        ))}
      </div>
    </>
  );
}
