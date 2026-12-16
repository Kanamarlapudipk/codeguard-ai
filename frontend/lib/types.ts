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
  status?: "queued" | "running" | "completed" | "failed" | "cancelled";
  quality_score?: number;
  repository_name?: string;
  pull_request_number?: number;
  created_at?: string;
  duration_seconds?: number;
  token_usage?: number;
  estimated_cost?: number;
  findings?: Finding[];
};
