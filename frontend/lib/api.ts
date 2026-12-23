import type {
  PreparedPRReview,
  PreparePRReviewRequest,
} from "./types";

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public data?: unknown,
  ) {
    super(message);
  }
}

const baseUrl = process.env.NEXT_PUBLIC_API_BASE_URL || "/backend";

export async function api<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const response = await fetch(`${baseUrl}${path}`, {
    ...init,
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...init.headers,
    },
  });

  const text = await response.text();
  let data: unknown = null;

  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }

  if (!response.ok) {
    const payload =
      typeof data === "object" && data !== null
        ? (data as Record<string, unknown>)
        : {};

    const error =
      typeof payload.error === "object" && payload.error !== null
        ? (payload.error as Record<string, unknown>)
        : {};

    const message =
      typeof payload.detail === "string"
        ? payload.detail
        : typeof error.message === "string"
          ? error.message
          : `Request failed (${response.status})`;

    throw new ApiError(message, response.status, data);
  }

  return data as T;
}

export const endpoints = {
  health: () =>
    api<{ status: "ok" }>("/api/v1/health"),

  ready: () =>
    api<{ status: "ready" }>("/api/v1/ready"),

  repositories: () =>
    api<unknown[]>("/api/v1/repositories"),

  syncRepositories: () =>
    api<{
      github_login: string;
      personal_repository_count: number;
      created: number;
      updated: number;
    }>("/api/v1/repositories/sync", {
      method: "POST",
    }),

  repository: (owner: string, repo: string) =>
    api<unknown>(
      `/api/v1/repositories/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}`,
    ),

  pullRequests: (owner: string, repo: string) =>
    api<unknown[]>(
      `/api/v1/pull-requests/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}`,
    ),

  syncPullRequests: (owner: string, repo: string) =>
    api<{
      created: number;
      updated: number;
      count: number;
    }>(
      `/api/v1/pull-requests/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/sync`,
      {
        method: "POST",
      },
    ),

  reviews: () =>
    api<unknown[]>("/api/v1/reviews"),

  review: (id: string) =>
    api<unknown>(
      `/api/v1/reviews/${encodeURIComponent(id)}`,
    ),

  findings: (reviewId: string) =>
    api<unknown[]>(
      `/api/v1/reviews/${encodeURIComponent(reviewId)}/findings`,
    ),

  finding: (findingId: string) =>
    api<unknown>(
      `/api/v1/findings/${encodeURIComponent(findingId)}`,
    ),

  changedFiles: (
    owner: string,
    repo: string,
    number: number,
  ) =>
    api<unknown[]>(
      `/api/v1/pull-requests/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/${number}/files`,
    ),

  preparePRReview: (body: PreparePRReviewRequest) =>
    api<PreparedPRReview>("/api/v1/reviews/prepare-pr", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  createReview: (body: {
    repository_id: string;
    pull_request_id?: string;
    code: string;
    file_path?: string;
    idempotency_key?: string;
  }) =>
    api<{
      review_id: string;
      status: string;
    }>("/api/v1/reviews", {
      method: "POST",
      body: JSON.stringify({
        ...body,
        input_type: "manual",
      }),
    }),

  githubLogin: "/api/v1/auth/github/login",
};