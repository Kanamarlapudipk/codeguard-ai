export type RepositoryRoute = {
  owner: string;
  repo: string;
};

export function decodeRouteSegments(segments: unknown): string[] | null {
  if (!Array.isArray(segments) || !segments.every((segment) => typeof segment === "string")) {
    return null;
  }

  try {
    return segments.map((segment: string) => decodeURIComponent(segment));
  } catch {
    return null;
  }
}

function isValidSegment(value: string): boolean {
  return (
    value.length > 0 &&
    value !== "." &&
    value !== ".." &&
    !/[\/\\?#\u0000-\u001f]/.test(value)
  );
}

export function parseRepositoryFullName(fullName: unknown): RepositoryRoute | null {
  if (typeof fullName !== "string") return null;
  const [owner, repo, ...extra] = fullName.split("/");
  if (!owner || !repo || extra.length > 0) return null;
  if (!isValidSegment(owner) || !isValidSegment(repo)) return null;
  return { owner, repo };
}

export function parseRepositoryRouteSegments(segments: unknown): RepositoryRoute | null {
  const decoded = decodeRouteSegments(segments);
  if (!decoded) return null;

  if (decoded.length === 2) return parseRepositoryFullName(`${decoded[0]}/${decoded[1]}`);
  if (decoded.length === 1) return parseRepositoryFullName(decoded[0]);
  return null;
}

export function parseUuidRouteId(value: unknown): string | null {
  if (
    typeof value !== "string" ||
    !/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(
      value,
    )
  ) {
    return null;
  }
  return value;
}

export function repositoryHref(fullName: unknown): string | null {
  const route = parseRepositoryFullName(fullName);
  if (!route) return null;
  return `/repositories/${encodeURIComponent(route.owner)}/${encodeURIComponent(route.repo)}`;
}
