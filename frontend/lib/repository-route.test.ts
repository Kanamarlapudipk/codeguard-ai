import { describe, expect, it } from "vitest";
import {
  parseUuidRouteId,
  parseRepositoryFullName,
  parseRepositoryRouteSegments,
  repositoryHref,
} from "./repository-route";
import {
  parsePullRequestRouteSegments,
  pullRequestHref,
} from "./pull-request-route";

describe("repository routes", () => {
  it("parses separate owner and repository segments", () => {
    expect(parseRepositoryRouteSegments(["Kanamarlapudipk", "codeguard-ai"])).toEqual({
      owner: "Kanamarlapudipk",
      repo: "codeguard-ai",
    });
  });

  it("accepts a legacy decoded owner/repository identifier", () => {
    expect(parseRepositoryRouteSegments(["Kanamarlapudipk/codeguard-ai"])).toEqual({
      owner: "Kanamarlapudipk",
      repo: "codeguard-ai",
    });
  });

  it("decodes a legacy percent-encoded owner/repository identifier", () => {
    expect(parseRepositoryRouteSegments(["Kanamarlapudipk%2Fcodeguard-ai"])).toEqual({
      owner: "Kanamarlapudipk",
      repo: "codeguard-ai",
    });
  });

  it("builds canonical URLs with separate encoded segments", () => {
    expect(repositoryHref("Kanamarlapudipk/codeguard-ai")).toBe(
      "/repositories/Kanamarlapudipk/codeguard-ai",
    );
  });

  it.each([
    undefined,
    [],
    ["owner"],
    ["owner", "repo", "extra"],
    ["owner/repo/extra"],
    ["owner", "../repo"],
    ["owner", "repo?query"],
  ])("rejects malformed repository route values: %j", (segments) => {
    expect(parseRepositoryRouteSegments(segments)).toBeNull();
  });

  it.each(["owner", "owner/repo/extra", "owner/../repo", "owner/repo?query"])(
    "rejects malformed repository names: %s",
    (fullName) => {
      expect(parseRepositoryFullName(fullName)).toBeNull();
    },
  );

  it("accepts valid review and finding UUIDs and rejects malformed IDs", () => {
    const id = "550e8400-e29b-41d4-a716-446655440000";
    expect(parseUuidRouteId(id)).toBe(id);
    expect(parseUuidRouteId("not-a-uuid")).toBeNull();
    expect(parseUuidRouteId(["not-a-uuid"])).toBeNull();
  });
});

describe("pull request routes", () => {
  it("parses separate owner, repository and number segments", () => {
    expect(parsePullRequestRouteSegments(["Kanamarlapudipk", "codeguard-ai", "2"])).toEqual({
      owner: "Kanamarlapudipk",
      repo: "codeguard-ai",
      number: 2,
    });
  });

  it("accepts the legacy percent-encoded pull request identifier", () => {
    expect(parsePullRequestRouteSegments(["Kanamarlapudipk%2Fcodeguard-ai%2F2"])).toEqual({
      owner: "Kanamarlapudipk",
      repo: "codeguard-ai",
      number: 2,
    });
  });

  it("generates canonical pull request URLs", () => {
    expect(pullRequestHref("Kanamarlapudipk/codeguard-ai", 2)).toBe(
      "/pull-requests/Kanamarlapudipk/codeguard-ai/2",
    );
  });

  it.each([
    undefined,
    [],
    ["owner/repo"],
    ["owner", "repo"],
    ["owner", "repo", "0"],
    ["owner", "repo", "2.5"],
    ["owner", "repo", "not-a-number"],
    ["owner", "repo", "9007199254740992"],
    ["owner/repo/2/extra"],
  ])("rejects malformed pull request route values: %j", (segments) => {
    expect(parsePullRequestRouteSegments(segments)).toBeNull();
  });
});
