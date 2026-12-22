export type Repository = {
  id: string;
  name: string;
  full_name?: string;
  private?: boolean;
  default_branch?: string;
  html_url?: string;
  updated_at?: string;
};

export type PullRequest = {
  id: string;
  number: number;
  title: string;
  state?: string;
  author?: string;
  head_branch?: string;
  base_branch?: string;
  updated_at?: string;
  repository_name?: string;
};

export type Finding = {
  id: string;
  review_id?: string;
  agent_name?: string;
  title: string;
  description?: string;
  severity?: "critical" | "high" | "medium" | "low" | "info";
  category?: string;
  agent?: string;
  file_path?: string;
  line_start?: number;
  line_end?: number;
  line_number?: number;
  confidence?: number;
  explanation?: string;
  remediation?: string;
  before?: string;
  after?: string;
  diff?: string;
  verified?: boolean;
};

export type Review = {
  id: string;
  title?: string;
  status?: ReviewStatus;
  quality_score?: number;
  repository_name?: string;
  pull_request_number?: number;
  created_at?: string;
  duration_seconds?: number;
  token_usage?: number;
  estimated_cost?: number;
  findings?: Finding[];
};

export type ReviewStatus =
  | "pending"
  | "queued"
  | "running"
  | "completed"
  | "failed"
  | "cancelled";

export type SkippedReviewFileReason =
  | "missing_filename"
  | "excluded_file"
  | "missing_patch"
  | "file_size_limit"
  | "invalid_or_empty_diff";

export type SkippedReviewFile = {
  path: string;
  reason: SkippedReviewFileReason;
};

export type ReviewIngestion = {
  total_files: number;
  accepted_files: number;
  truncated_files: number;
  total_patch_bytes: number;
  complete: boolean;
  skipped_files: SkippedReviewFile[];
  chunk_count: number;
};

export type PreparePRReviewRequest = {
  repository_id: string;
  pull_request_id: string;
};

export type PreparedPRReview = {
  input_type: "github_pr";
  repository_id: string;
  repository_name: string;
  pull_request_id: string;
  pull_number: number;
  head_sha: string;
  base_sha: string;
  idempotency_key: string;
  ingestion: ReviewIngestion;
  existing_review_id: string | null;
  existing_review_status: ReviewStatus | null;
  execution_enabled: boolean;
};