import { decodeRouteSegments, parseRepositoryFullName } from "./repository-route";

export type PullRequestRoute = {
  owner: string;
  repo: string;
  number: number;
};

export function parsePullRequestRouteSegments(segments: unknown): PullRequestRoute | null {
  const decoded = decodeRouteSegments(segments);
  if (!decoded) return null;

  const parts = decoded.length === 1 ? decoded[0].split("/") : decoded;
  if (parts.length !== 3) return null;
  const repository = parseRepositoryFullName(`${parts[0]}/${parts[1]}`);
  if (!repository || !/^[1-9]\d*$/.test(parts[2])) return null;

  const number = Number(parts[2]);
  if (!Number.isSafeInteger(number)) return null;
  return { ...repository, number };
}

export function pullRequestHref(fullName: unknown, number: unknown): string | null {
  const repository = parseRepositoryFullName(fullName);
  if (
    !repository ||
    typeof number !== "number" ||
    !Number.isSafeInteger(number) ||
    number < 1
  ) {
    return null;
  }
  return `/pull-requests/${encodeURIComponent(repository.owner)}/${encodeURIComponent(repository.repo)}/${number}`;
}
