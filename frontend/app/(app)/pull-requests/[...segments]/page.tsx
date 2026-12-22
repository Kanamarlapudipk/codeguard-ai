"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";

import { useParams } from "next/navigation";

import {
  EmptyState,
  ErrorState,
  Spinner,
} from "@/components/ui";

import { PRReviewSummary } from "@/components/pr-review-summary";

import { endpoints } from "@/lib/api";

import { resolvePRReviewRequest } from "@/lib/pr-review";

import {
  parsePullRequestRouteSegments,
} from "@/lib/pull-request-route";

import type {
  PullRequestRoute,
} from "@/lib/pull-request-route";

import type { PreparedPRReview } from "@/lib/types";

type ChangedFile = {
  path: string;
  lines: Array<{ content: string }>;
};

function isChangedFile(
  value: unknown,
): value is ChangedFile {
  if (
    typeof value !== "object" ||
    value === null
  ) {
    return false;
  }

  const file = value as Record<string, unknown>;

  return (
    typeof file.path === "string" &&
    Array.isArray(file.lines) &&
    file.lines.every(
      (line: unknown) =>
        typeof line === "object" &&
        line !== null &&
        typeof (
          line as Record<string, unknown>
        ).content === "string",
    )
  );
}

function PullRequestContent({
  owner,
  repo,
  number,
}: PullRequestRoute) {
  const [files, setFiles] = useState<ChangedFile[]>([]);

  const [loading, setLoading] = useState(true);

  const [loadError, setLoadError] = useState("");

  const [preparing, setPreparing] = useState(false);

  const [prepareError, setPrepareError] = useState("");

  const [prepared, setPrepared] =
    useState<PreparedPRReview | null>(null);

  const loadRequestId = useRef(0);

  const prepareRequestId = useRef(0);

  const prepareInFlight = useRef(false);

  const load = useCallback(async () => {
    const requestId = ++loadRequestId.current;

    ++prepareRequestId.current;

    prepareInFlight.current = false;

    setLoading(true);
    setLoadError("");
    setFiles([]);

    setPreparing(false);
    setPrepareError("");
    setPrepared(null);

    try {
      const response = await endpoints.changedFiles(
        owner,
        repo,
        number,
      );

      if (
        !Array.isArray(response) ||
        !response.every(isChangedFile)
      ) {
        throw new Error(
          "Invalid changed files response",
        );
      }

      if (requestId !== loadRequestId.current) {
        return;
      }

      setFiles(response);
    } catch (requestError) {
      if (requestId !== loadRequestId.current) {
        return;
      }

      setFiles([]);

      setLoadError(
        requestError instanceof Error
          ? requestError.message
          : "Unable to load pull request",
      );
    } finally {
      if (requestId === loadRequestId.current) {
        setLoading(false);
      }
    }
  }, [owner, repo, number]);

  const invalidateRequests = useCallback(() => {
    ++loadRequestId.current;
    ++prepareRequestId.current;
    prepareInFlight.current = false;
  }, []);

  useEffect(() => {
    void load();

    return invalidateRequests;
  }, [load, invalidateRequests]);

  async function prepareReview() {
    if (
      loading ||
      loadError ||
      files.length === 0 ||
      prepareInFlight.current
    ) {
      return;
    }

    prepareInFlight.current = true;

    const requestId = ++prepareRequestId.current;

    setPreparing(true);
    setPrepareError("");
    setPrepared(null);

    try {
      const request = await resolvePRReviewRequest(
        owner,
        repo,
        number,
      );

      if (
        requestId !== prepareRequestId.current
      ) {
        return;
      }

      const result =
        await endpoints.preparePRReview(request);

      if (
        requestId !== prepareRequestId.current
      ) {
        return;
      }

      if (
        !result ||
        result.input_type !== "github_pr" ||
        result.repository_id !== request.repository_id ||
        result.pull_request_id !== request.pull_request_id ||
        result.repository_name !== `${owner}/${repo}` ||
        result.pull_number !== number ||
        !result.ingestion ||
        !Array.isArray(
          result.ingestion.skipped_files,
        )
      ) {
        throw new Error(
          "Invalid PR preparation response",
        );
      }

      setPrepared(result);
    } catch (requestError) {
      if (
        requestId !== prepareRequestId.current
      ) {
        return;
      }

      setPrepared(null);

      setPrepareError(
        requestError instanceof Error
          ? requestError.message
          : "Unable to prepare AI review",
      );
    } finally {
      if (
        requestId === prepareRequestId.current
      ) {
        prepareInFlight.current = false;
        setPreparing(false);
      }
    }
  }

  if (loading) {
    return (
      <Spinner label="Loading pull request" />
    );
  }

  if (loadError) {
    return (
      <ErrorState
        message={loadError}
        retry={load}
      />
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-sm text-slate-500">
            {owner}/{repo}
          </p>

          <h1 className="text-2xl font-bold">
            Pull request #{number}
          </h1>

          <p className="mt-1 text-sm text-slate-500">
            Inspect changed files and prepare a
            structured AI review.
          </p>
        </div>

        {files.length > 0 && (
          <button
            type="button"
            className="btn-primary disabled:cursor-not-allowed disabled:opacity-50"
            disabled={preparing}
            onClick={() => void prepareReview()}
          >
            {preparing
              ? "Preparing review..."
              : prepared
                ? "Prepare again"
                : "Prepare review"}
          </button>
        )}
      </div>

      {preparing && (
        <div
          className="card space-y-2 p-5"
          aria-busy="true"
        >
          <Spinner label="Preparing structured review" />

          <p className="text-sm text-slate-500">
            Validating repository ownership,
            commit snapshot, changed files and
            review chunks.
          </p>
        </div>
      )}

      {prepareError && (
        <ErrorState
          title="Unable to prepare review"
          message={prepareError}
          retry={prepareReview}
        />
      )}

      {prepared && (
        <PRReviewSummary prepared={prepared} />
      )}

      <section
        className="space-y-3"
        aria-labelledby="changed-files-heading"
      >
        <div>
          <h2
            id="changed-files-heading"
            className="text-lg font-semibold"
          >
            Changed files
          </h2>

          <p className="mt-1 text-sm text-slate-500">
            {files.length} file(s) available in
            the current diff preview.
          </p>
        </div>

        {files.length === 0 ? (
          <EmptyState
            title="No changed files"
            description="This pull request has no files available for review."
          />
        ) : (
          <div className="card divide-y">
            {files.map((file, index) => (
              <div
                className="p-4"
                key={`${file.path}-${index}`}
              >
                <p className="break-all font-medium">
                  {file.path}
                </p>

                <p className="mt-1 text-xs text-slate-500">
                  {file.lines.length} diff lines
                </p>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}

export default function PullRequestDetail() {
  const params =
    useParams<{ segments: string[] }>();

  const route = parsePullRequestRouteSegments(
    params.segments,
  );

  if (!route) {
    return (
      <ErrorState
        message="Pull request path is invalid"
      />
    );
  }

  return (
    <PullRequestContent
      key={JSON.stringify([
        route.owner,
        route.repo,
        route.number,
      ])}
      owner={route.owner}
      repo={route.repo}
      number={route.number}
    />
  );
}