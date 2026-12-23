import {
  afterEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";

import { endpoints } from "./api";

import {
  resolveRepositoryId,
  resolvePullRequestId,
  resolvePRReviewRequest,
} from "./pr-review";

const repositoryId =
  "550e8400-e29b-41d4-a716-446655440000";

const pullRequestId =
  "550e8400-e29b-41d4-a716-446655440001";

const repositoryName = "personal-owner/demo";

const repository = {
  id: repositoryId,
  github_id: 123456,
  full_name: repositoryName,
  default_branch: "main",
  private: false,
};

const pullRequest = {
  id: pullRequestId,
  number: 7,
  title: "Improve input validation",
  state: "open",
  repository_name: repositoryName,
};

afterEach(() => {
  vi.restoreAllMocks();
});

describe("resolveRepositoryId", () => {
  it("returns the database UUID", () => {
    expect(
      resolveRepositoryId(
        [repository],
        repositoryName,
      ),
    ).toBe(repositoryId);
  });

  it("rejects missing repositories", () => {
    expect(() =>
      resolveRepositoryId([], repositoryName),
    ).toThrow("Repository is not synchronized");
  });

  it("rejects a different repository", () => {
    expect(() =>
      resolveRepositoryId(
        [repository],
        "another-owner/demo",
      ),
    ).toThrow("Repository is not synchronized");
  });

  it("rejects numeric GitHub IDs", () => {
    expect(() =>
      resolveRepositoryId(
        [{ ...repository, id: 123456 }],
        repositoryName,
      ),
    ).toThrow(
      "Repository database identifier is invalid",
    );
  });

  it("rejects malformed UUIDs", () => {
    expect(() =>
      resolveRepositoryId(
        [{ ...repository, id: "invalid-id" }],
        repositoryName,
      ),
    ).toThrow(
      "Repository database identifier is invalid",
    );
  });

  it("rejects duplicate repository matches", () => {
    expect(() =>
      resolveRepositoryId(
        [repository, repository],
        repositoryName,
      ),
    ).toThrow("Multiple synchronized repositories");
  });

  it("ignores malformed unrelated records", () => {
    expect(
      resolveRepositoryId(
        [null, false, "invalid", {}, repository],
        repositoryName,
      ),
    ).toBe(repositoryId);
  });
});

describe("resolvePullRequestId", () => {
  it("returns the pull request database UUID", () => {
    expect(
      resolvePullRequestId(
        [pullRequest],
        repositoryName,
        7,
      ),
    ).toBe(pullRequestId);
  });

  it("rejects missing pull requests", () => {
    expect(() =>
      resolvePullRequestId([], repositoryName, 7),
    ).toThrow("Pull request is not synchronized");
  });

  it("rejects a different pull request number", () => {
    expect(() =>
      resolvePullRequestId(
        [pullRequest],
        repositoryName,
        8,
      ),
    ).toThrow("Pull request is not synchronized");
  });

  it("rejects pull requests from another repository", () => {
    expect(() =>
      resolvePullRequestId(
        [
          {
            ...pullRequest,
            repository_name: "another-owner/demo",
          },
        ],
        repositoryName,
        7,
      ),
    ).toThrow("Pull request is not synchronized");
  });

  it("rejects closed pull requests", () => {
    expect(() =>
      resolvePullRequestId(
        [{ ...pullRequest, state: "closed" }],
        repositoryName,
        7,
      ),
    ).toThrow("Only open pull requests");
  });

  it("rejects invalid pull request UUIDs", () => {
    expect(() =>
      resolvePullRequestId(
        [{ ...pullRequest, id: "invalid-id" }],
        repositoryName,
        7,
      ),
    ).toThrow(
      "Pull request database identifier is invalid",
    );
  });

  it("rejects numeric pull request IDs", () => {
    expect(() =>
      resolvePullRequestId(
        [{ ...pullRequest, id: 7 }],
        repositoryName,
        7,
      ),
    ).toThrow(
      "Pull request database identifier is invalid",
    );
  });

  it("rejects duplicate pull request matches", () => {
    expect(() =>
      resolvePullRequestId(
        [pullRequest, pullRequest],
        repositoryName,
        7,
      ),
    ).toThrow(
      "Multiple synchronized pull requests",
    );
  });

  it("ignores malformed unrelated records", () => {
    expect(
      resolvePullRequestId(
        [null, false, {}, pullRequest],
        repositoryName,
        7,
      ),
    ).toBe(pullRequestId);
  });
});

describe("resolvePRReviewRequest", () => {
  it("resolves both database UUIDs", async () => {
    const repositories = vi
      .spyOn(endpoints, "repositories")
      .mockResolvedValue([repository]);

    const pullRequests = vi
      .spyOn(endpoints, "pullRequests")
      .mockResolvedValue([pullRequest]);

    const prepare = vi.spyOn(
      endpoints,
      "preparePRReview",
    );

    const create = vi.spyOn(
      endpoints,
      "createReview",
    );

    const result = await resolvePRReviewRequest(
      "personal-owner",
      "demo",
      7,
    );

    expect(result).toEqual({
      repository_id: repositoryId,
      pull_request_id: pullRequestId,
    });

    expect(repositories).toHaveBeenCalledTimes(1);

    expect(pullRequests).toHaveBeenCalledWith(
      "personal-owner",
      "demo",
    );

    expect(prepare).not.toHaveBeenCalled();
    expect(create).not.toHaveBeenCalled();
  });

  it("stops when the repository is not synchronized", async () => {
    vi.spyOn(
      endpoints,
      "repositories",
    ).mockResolvedValue([]);

    const pullRequests = vi.spyOn(
      endpoints,
      "pullRequests",
    );

    await expect(
      resolvePRReviewRequest(
        "personal-owner",
        "demo",
        7,
      ),
    ).rejects.toThrow(
      "Repository is not synchronized",
    );

    expect(pullRequests).not.toHaveBeenCalled();
  });

  it("rejects invalid route values before API calls", async () => {
    const repositories = vi.spyOn(
      endpoints,
      "repositories",
    );

    await expect(
      resolvePRReviewRequest(
        "personal-owner",
        "../demo",
        7,
      ),
    ).rejects.toThrow(
      "Pull request path is invalid",
    );

    expect(repositories).not.toHaveBeenCalled();
  });

  it.each([0, -1, 1.5, NaN, Infinity])(
    "rejects invalid pull request number %s",
    async (number) => {
      const repositories = vi.spyOn(
        endpoints,
        "repositories",
      );

      await expect(
        resolvePRReviewRequest(
          "personal-owner",
          "demo",
          number,
        ),
      ).rejects.toThrow(
        "Pull request path is invalid",
      );

      expect(repositories).not.toHaveBeenCalled();
    },
  );

  it("propagates repository API errors", async () => {
    vi.spyOn(
      endpoints,
      "repositories",
    ).mockRejectedValue(
      new Error("Authentication required"),
    );

    await expect(
      resolvePRReviewRequest(
        "personal-owner",
        "demo",
        7,
      ),
    ).rejects.toThrow(
      "Authentication required",
    );
  });

  it("propagates pull request API errors", async () => {
    vi.spyOn(
      endpoints,
      "repositories",
    ).mockResolvedValue([repository]);

    vi.spyOn(
      endpoints,
      "pullRequests",
    ).mockRejectedValue(
      new Error("Forbidden"),
    );

    await expect(
      resolvePRReviewRequest(
        "personal-owner",
        "demo",
        7,
      ),
    ).rejects.toThrow("Forbidden");
  });

  it("rejects malformed repository list responses", async () => {
    vi.spyOn(
      endpoints,
      "repositories",
    ).mockResolvedValue(
      null as unknown as unknown[],
    );

    await expect(
      resolvePRReviewRequest(
        "personal-owner",
        "demo",
        7,
      ),
    ).rejects.toThrow(
      "Invalid repository list response",
    );
  });

  it("rejects malformed pull request list responses", async () => {
    vi.spyOn(
      endpoints,
      "repositories",
    ).mockResolvedValue([repository]);

    vi.spyOn(
      endpoints,
      "pullRequests",
    ).mockResolvedValue(
      null as unknown as unknown[],
    );

    await expect(
      resolvePRReviewRequest(
        "personal-owner",
        "demo",
        7,
      ),
    ).rejects.toThrow(
      "Invalid pull request list response",
    );
  });
});