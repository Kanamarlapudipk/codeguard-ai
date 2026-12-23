import { endpoints } from "./api";
import { parseRepositoryFullName, parseUuidRouteId } from "./repository-route";
import type { PreparePRReviewRequest } from "./types";

function isRecord(
  value: unknown,
): value is Record<string, unknown> {
  return (
    typeof value === "object" &&
    value !== null &&
    !Array.isArray(value)
  );
}

export function resolveRepositoryId(
  repositories: unknown[],
  repositoryName: string,
): string {
  const matches = repositories.filter(
    (repository) =>
      isRecord(repository) &&
      repository.full_name === repositoryName,
  );

  if (matches.length === 0) {
    throw new Error(
      "Repository is not synchronized. Sync your personal repositories first.",
    );
  }

  if (matches.length !== 1) {
    throw new Error(
      "Multiple synchronized repositories match this repository.",
    );
  }

  const repository = matches[0];

  if (!isRecord(repository)) {
    throw new Error("Invalid repository record");
  }

  const repositoryId = parseUuidRouteId(repository.id);

  if (!repositoryId) {
    throw new Error(
      "Repository database identifier is invalid",
    );
  }

  return repositoryId;
}

export function resolvePullRequestId(
  pullRequests: unknown[],
  repositoryName: string,
  pullNumber: number,
): string {
  const matches = pullRequests.filter(
    (pullRequest) =>
      isRecord(pullRequest) &&
      pullRequest.number === pullNumber &&
      pullRequest.repository_name === repositoryName,
  );

  if (matches.length === 0) {
    throw new Error(
      "Pull request is not synchronized with this repository.",
    );
  }

  if (matches.length !== 1) {
    throw new Error(
      "Multiple synchronized pull requests match this identifier.",
    );
  }

  const pullRequest = matches[0];

  if (!isRecord(pullRequest)) {
    throw new Error("Invalid pull request record");
  }

  if (pullRequest.state !== "open") {
    throw new Error(
      "Only open pull requests can be prepared for AI review",
    );
  }

  const pullRequestId = parseUuidRouteId(pullRequest.id);

  if (!pullRequestId) {
    throw new Error(
      "Pull request database identifier is invalid",
    );
  }

  return pullRequestId;
}

export async function resolvePRReviewRequest(
  owner: string,
  repo: string,
  pullNumber: number,
): Promise<PreparePRReviewRequest> {
  const repositoryName = `${owner}/${repo}`;
  const route = parseRepositoryFullName(repositoryName);

  if (
    !route ||
    route.owner !== owner ||
    route.repo !== repo ||
    !Number.isSafeInteger(pullNumber) ||
    pullNumber < 1
  ) {
    throw new Error("Pull request path is invalid");
  }

  const repositories = await endpoints.repositories();

  if (!Array.isArray(repositories)) {
    throw new Error("Invalid repository list response");
  }

  const repositoryId = resolveRepositoryId(
    repositories,
    repositoryName,
  );

  const pullRequests = await endpoints.pullRequests(
    route.owner,
    route.repo,
  );

  if (!Array.isArray(pullRequests)) {
    throw new Error("Invalid pull request list response");
  }

  const pullRequestId = resolvePullRequestId(
    pullRequests,
    repositoryName,
    pullNumber,
  );

  return {
    repository_id: repositoryId,
    pull_request_id: pullRequestId,
  };
}