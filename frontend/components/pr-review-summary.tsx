import Link from "next/link";
import { parseUuidRouteId } from "@/lib/repository-route";
import type {
  PreparedPRReview,
  SkippedReviewFileReason,
} from "@/lib/types";

type PRReviewSummaryProps = {
  prepared: PreparedPRReview;
};

const skippedReasonLabels: Record<
  SkippedReviewFileReason,
  string
> = {
  missing_filename: "Missing filename",
  excluded_file: "Excluded generated or dependency file",
  missing_patch: "Diff unavailable",
  file_size_limit: "File exceeds size limit",
  invalid_or_empty_diff: "Invalid or empty diff",
};

function formatBytes(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`;
  }

  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(2)} KiB`;
  }

  return `${(bytes / (1024 * 1024)).toFixed(2)} MiB`;
}

export function PRReviewSummary({
  prepared,
}: PRReviewSummaryProps) {
  const ingestion = prepared.ingestion;

  const existingReviewId = parseUuidRouteId(
    prepared.existing_review_id,
  );

  const metrics = [
    {
      label: "Total files",
      value: ingestion.total_files,
    },
    {
      label: "Accepted files",
      value: ingestion.accepted_files,
    },
    {
      label: "Skipped files",
      value: ingestion.skipped_files.length,
    },
    {
      label: "Truncated files",
      value: ingestion.truncated_files,
    },
    {
      label: "Review chunks",
      value: ingestion.chunk_count,
    },
    {
      label: "Accepted patch size",
      value: formatBytes(
        ingestion.total_patch_bytes,
      ),
    },
  ];

  return (
    <section
      className="card space-y-5 p-5"
      aria-labelledby="pr-preparation-heading"
    >
      <div>
        <h2
          id="pr-preparation-heading"
          className="text-lg font-semibold"
        >
          Review preparation summary
        </h2>

        <p className="mt-1 text-sm text-slate-500">
          {prepared.repository_name}
          {" | "}
          PR #{prepared.pull_number}
        </p>
      </div>

      <div
        role="status"
        className={
          ingestion.complete
            ? "rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-sm"
            : "rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-sm"
        }
      >
        <p className="font-semibold">
          {ingestion.complete
            ? "Complete diff preparation"
            : "Partial diff preparation"}
        </p>

        <p className="mt-1">
          {ingestion.complete
            ? "All reported changed files were accepted without detected truncation."
            : "Some changed files were skipped or truncated. A future review may not cover the entire pull request."}
        </p>
      </div>

      <dl className="grid grid-cols-2 gap-3 lg:grid-cols-3">
        {metrics.map((metric) => (
          <div
            key={metric.label}
            className="rounded-lg border border-slate-500/20 p-3"
          >
            <dt className="text-xs text-slate-500">
              {metric.label}
            </dt>

            <dd className="mt-1 text-xl font-semibold">
              {metric.value}
            </dd>
          </div>
        ))}
      </dl>

      <div className="space-y-3">
        <h3 className="font-medium">
          Prepared commit snapshot
        </h3>

        <dl className="space-y-2 text-sm">
          <div>
            <dt className="text-slate-500">
              Head commit
            </dt>

            <dd className="break-all font-mono text-xs">
              {prepared.head_sha}
            </dd>
          </div>

          <div>
            <dt className="text-slate-500">
              Base commit
            </dt>

            <dd className="break-all font-mono text-xs">
              {prepared.base_sha}
            </dd>
          </div>
        </dl>
      </div>

      {ingestion.skipped_files.length > 0 && (
        <div className="space-y-3">
          <h3 className="font-medium">
            Skipped files
          </h3>

          <ul className="divide-y divide-slate-500/20 rounded-lg border border-slate-500/20">
            {ingestion.skipped_files.map(
              (file, index) => (
                <li
                  key={`${file.path}-${index}`}
                  className="p-3"
                >
                  <p className="break-all font-mono text-xs">
                    {file.path}
                  </p>

                  <p className="mt-1 text-xs text-slate-500">
                    {skippedReasonLabels[file.reason] ??
                      "Unknown skip reason"}
                  </p>
                </li>
              ),
            )}
          </ul>
        </div>
      )}

      {ingestion.truncated_files > 0 && (
        <div
          role="alert"
          className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-sm"
        >
          {ingestion.truncated_files} file(s) contain
          potentially incomplete diffs. Missing
          changes cannot be analyzed reliably.
        </div>
      )}

      {existingReviewId && (
        <div className="space-y-2 rounded-lg border border-slate-500/20 p-3">
          <h3 className="font-medium">
            Existing review
          </h3>

          <p className="text-sm text-slate-500">
            Status:{" "}
            {prepared.existing_review_status ??
              "unknown"}
          </p>

          <Link
            className="text-sm font-medium text-violet-600 hover:underline"
            href={`/reviews/${encodeURIComponent(existingReviewId)}`}
          >
            View existing review
          </Link>
        </div>
      )}

      <div className="space-y-3 border-t border-slate-500/20 pt-4">
        <h3 className="font-medium">
          AI review execution
        </h3>

        <p className="text-sm text-slate-500">
          {!prepared.execution_enabled
            ? "Structured AI review execution is not enabled yet."
            : "Execution controls are not available in this preparation-only interface."}
        </p>

        <button
          type="button"
          className="btn-primary cursor-not-allowed opacity-50"
          disabled
        >
          Start AI review
        </button>

        <p className="text-xs text-slate-500">
          Preparation does not create a review job,
          execute AI agents, or publish GitHub
          comments.
        </p>
      </div>
    </section>
  );
}