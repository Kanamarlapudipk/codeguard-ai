import { expect, test } from "@playwright/test";

async function mockAuthenticatedSession(page: import("@playwright/test").Page) {
  await page.route("**/backend/api/v1/auth/session", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ id: "route-test-user", username: "Kanamarlapudipk" }),
    }),
  );
}

test("landing page renders primary navigation", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveTitle(/CodeGuard AI/i);
  await expect(page.getByRole("heading", { name: /review code with greater confidence/i })).toBeVisible();
  await expect(page.getByRole("link", { name: /sign in/i }).first()).toBeVisible();
});

test("login page exposes GitHub OAuth action", async ({ page }) => {
  await page.goto("/login");
  await expect(page.getByRole("heading", { name: /sign in/i })).toBeVisible();
  await expect(page.getByRole("button", { name: /continue with github/i })).toBeVisible();
});

test("protected overview reports authentication rather than fake data", async ({ page }) => {
  await page.goto("/overview");
  await expect(page.getByRole("heading", { name: /sign in with github/i })).toBeVisible({ timeout: 10_000 });
  await expect(page.getByRole("link", { name: /continue with github/i })).toBeVisible();
});

test("Docker proxy health and readiness endpoints are reachable", async ({ request }) => {
  const health = await request.get("/backend/api/v1/health");
  expect(health.status()).toBe(200);
  await expect.poll(async () => (await health.json()).status).toBe("ok");

  const ready = await request.get("/backend/api/v1/ready");
  expect(ready.status()).toBe(200);
  await expect.poll(async () => (await ready.json()).status).toBe("ready");
});

test("application navigation pages render", async ({ page }) => {
  for (const path of ["/repositories", "/pull-requests", "/findings", "/progress", "/analytics", "/settings"]) {
    await page.goto(path);
    await expect(page).toHaveURL(new RegExp(`${path}$`));
  }
});

test("unauthenticated workspace shows sign-in instead of generic 401", async ({ page }) => {
  for (const path of ["/overview", "/repositories", "/pull-requests", "/findings", "/progress", "/analytics"]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { name: /sign in with github/i })).toBeVisible();
    await expect(page.getByText(/GitHub not connected/)).toBeVisible();
  }
});

test("repository links use separate segments and the legacy encoded route still loads", async ({ page }) => {
  await mockAuthenticatedSession(page);
  let syncRequestPath = "";

  await page.route("**/backend/api/v1/repositories", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([
        {
          id: "personal-repository",
          name: "codeguard-ai",
          full_name: "Kanamarlapudipk/codeguard-ai",
          default_branch: "main",
          private: false,
        },
      ]),
    }),
  );
  await page.route("**/backend/api/v1/repositories/**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        id: 1,
        name: "codeguard-ai",
        full_name: "Kanamarlapudipk/codeguard-ai",
        default_branch: "main",
        private: false,
        html_url: "https://github.com/Kanamarlapudipk/codeguard-ai",
      }),
    }),
  );
  await page.route("**/backend/api/v1/pull-requests/**", async (route) => {
    const url = new URL(route.request().url());
    if (route.request().method() === "POST") {
      syncRequestPath = url.pathname;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ created: 0, updated: 0, count: 0 }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: "[]",
    });
  });

  await page.goto("/repositories");
  const repositoryLink = page.getByRole("link", { name: /Kanamarlapudipk\/codeguard-ai/ });
  await expect(repositoryLink).toHaveAttribute(
    "href",
    "/repositories/Kanamarlapudipk/codeguard-ai",
  );
  await repositoryLink.click();
  await expect(page.getByRole("heading", { name: "Kanamarlapudipk/codeguard-ai" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "No pull requests" })).toBeVisible();

  await page.getByRole("button", { name: "Sync pull requests" }).click();
  await expect(page.getByRole("status")).toContainText("0 pull requests synchronized.");
  expect(syncRequestPath).toBe(
    "/backend/api/v1/pull-requests/Kanamarlapudipk/codeguard-ai/sync",
  );

  await page.goto(`/repositories/${encodeURIComponent("Kanamarlapudipk/codeguard-ai")}`);
  await expect(page.getByRole("heading", { name: "Kanamarlapudipk/codeguard-ai" })).toBeVisible();
});

test("repository detail handles malformed routes and backend access denial", async ({ page }) => {
  await mockAuthenticatedSession(page);

  await page.goto("/repositories/Kanamarlapudipk");
  await expect(page.locator("main [role=alert]")).toContainText("Repository path is invalid");

  await page.route("**/backend/api/v1/repositories/Kanamarlapudipk/private-repo", (route) =>
    route.fulfill({
      status: 404,
      contentType: "application/json",
      body: JSON.stringify({ detail: "Personal repository is not synchronized" }),
    }),
  );
  await page.goto("/repositories/Kanamarlapudipk/private-repo");
  await expect(page.locator("main [role=alert]")).toContainText(
    "Personal repository is not synchronized",
  );
  await expect(page.getByRole("button", { name: "Sync pull requests" })).toHaveCount(0);
});


const prRepository = {
  id: "550e8400-e29b-41d4-a716-446655440010",
  name: "codeguard-ai",
  full_name: "Kanamarlapudipk/codeguard-ai",
  default_branch: "main",
  private: false,
};

const preparedPullRequest = {
  id: "550e8400-e29b-41d4-a716-446655440011",
  number: 2,
  title: "Fix route parsing",
  state: "open",
  repository_name: prRepository.full_name,
};

const prDetailPath =
  "/pull-requests/Kanamarlapudipk/codeguard-ai/2";

const preparationResponse = {
  input_type: "github_pr",
  repository_id: prRepository.id,
  repository_name: prRepository.full_name,
  pull_request_id: preparedPullRequest.id,
  pull_number: 2,
  head_sha: "a".repeat(40),
  base_sha: "b".repeat(40),
  idempotency_key: `review:v1:github_pr:${"c".repeat(64)}`,
  ingestion: {
    total_files: 1,
    accepted_files: 1,
    truncated_files: 0,
    total_patch_bytes: 256,
    complete: true,
    skipped_files: [],
    chunk_count: 1,
  },
  existing_review_id: null,
  existing_review_status: null,
  execution_enabled: false,
};

async function mockPRPreparation(
  page: import("@playwright/test").Page,
) {
  await mockAuthenticatedSession(page);

  const preparationRequests: unknown[] = [];
  const unexpectedWrites: string[] = [];

  await page.route(
    "**/backend/api/v1/repositories",
    (route) =>
      route.fulfill({
        json: [prRepository],
      }),
  );

  await page.route(
    "**/backend/api/v1/repositories/Kanamarlapudipk/codeguard-ai",
    (route) =>
      route.fulfill({
        json: prRepository,
      }),
  );

  await page.route(
    "**/backend/api/v1/pull-requests/**",
    async (route) => {
      const pathname = new URL(
        route.request().url(),
      ).pathname;

      if (
        route.request().method() === "POST" &&
        pathname.endsWith("/sync")
      ) {
        await route.fulfill({
          json: {
            created: 0,
            updated: 1,
            count: 1,
          },
        });

        return;
      }

      if (pathname.endsWith("/files")) {
        await route.fulfill({
          json: [
            {
              path: "src/guard.ts",
              lines: [
                {
                  content: "return input != null;",
                },
              ],
            },
          ],
        });

        return;
      }

      await route.fulfill({
        json: [preparedPullRequest],
      });
    },
  );

  await page.route(
    /\/backend\/api\/v1\/reviews(?:\/.*)?$/,
    async (route) => {
      const request = route.request();

      const pathname = new URL(
        request.url(),
      ).pathname;

      if (
        request.method() === "POST" &&
        pathname.endsWith("/prepare-pr")
      ) {
        preparationRequests.push(
          request.postDataJSON(),
        );

        await route.fulfill({
          json: preparationResponse,
        });

        return;
      }

      if (request.method() !== "GET") {
        unexpectedWrites.push(pathname);

        await route.fulfill({
          status: 403,
          json: {
            detail:
              "Review writes are disabled in preparation tests",
          },
        });

        return;
      }

      await route.fulfill({ json: [] });
    },
  );

  return {
    preparationRequests,
    unexpectedWrites,
  };
}

test(
  "PR links from both pages open preparation-only details",
  async ({ page }) => {
    const {
      preparationRequests,
      unexpectedWrites,
    } = await mockPRPreparation(page);

    await page.goto(
      "/repositories/Kanamarlapudipk/codeguard-ai",
    );

    const repositoryPrLink = page.getByRole(
      "link",
      { name: /#2 Fix route parsing/ },
    );

    await expect(repositoryPrLink).toHaveAttribute(
      "href",
      prDetailPath,
    );

    await repositoryPrLink.click();

    await expect(
      page.getByRole("heading", {
        name: "Pull request #2",
      }),
    ).toBeVisible();

    await expect(
      page.getByText("src/guard.ts"),
    ).toBeVisible();

    expect(preparationRequests).toHaveLength(0);

    await page.goto("/pull-requests");

    const listPrLink = page.getByRole("link", {
      name: /#2 Fix route parsing/,
    });

    await expect(listPrLink).toHaveAttribute(
      "href",
      prDetailPath,
    );

    const prepareLink = page.getByRole("link", {
      name: "Prepare review",
      exact: true,
    });

    await expect(prepareLink).toHaveAttribute(
      "href",
      prDetailPath,
    );

    await prepareLink.click();

    await expect(
      page.getByRole("heading", {
        name: "Pull request #2",
      }),
    ).toBeVisible();

    await expect(
      page.getByRole("button", {
        name: "Prepare review",
        exact: true,
      }),
    ).toBeEnabled();

    expect(preparationRequests).toHaveLength(0);

    await expect(
      page.getByRole("button", {
        name: "Start AI review",
      }),
    ).toHaveCount(0);

    await page.goto(
      `/pull-requests/${encodeURIComponent(
        "Kanamarlapudipk/codeguard-ai/2",
      )}`,
    );

    await expect(
      page.getByRole("heading", {
        name: "Pull request #2",
      }),
    ).toBeVisible();

    expect(preparationRequests).toHaveLength(0);
    expect(unexpectedWrites).toHaveLength(0);
  },
);

test(
  "PR preparation sends database UUIDs and keeps execution disabled",
  async ({ page }) => {
    const {
      preparationRequests,
      unexpectedWrites,
    } = await mockPRPreparation(page);

    await page.goto(prDetailPath);

    await page.getByRole("button", {
      name: "Prepare review",
      exact: true,
    }).click();

    await expect(
      page.getByRole("heading", {
        name: "Review preparation summary",
      }),
    ).toBeVisible();

    expect(preparationRequests).toEqual([
      {
        repository_id: prRepository.id,
        pull_request_id: preparedPullRequest.id,
      },
    ]);

    await expect(
      page.getByText("Complete diff preparation", {
        exact: true,
      }),
    ).toBeVisible();

    await expect(
      page.getByText(preparationResponse.head_sha),
    ).toBeVisible();

    await expect(
      page.getByText(preparationResponse.base_sha),
    ).toBeVisible();

    await expect(
      page.getByText("256 B", {
        exact: true,
      }),
    ).toBeVisible();

    await expect(
      page.getByRole("button", {
        name: "Start AI review",
      }),
    ).toBeDisabled();

    await expect(page).toHaveURL(
      new RegExp(`${prDetailPath}$`),
    );

    expect(unexpectedWrites).toHaveLength(0);
  },
);

test(
  "partial preparation displays skipped and truncated files",
  async ({ page }) => {
    const { unexpectedWrites } =
      await mockPRPreparation(page);

    await page.route(
      "**/backend/api/v1/reviews/prepare-pr",
      (route) =>
        route.fulfill({
          json: {
            ...preparationResponse,
            ingestion: {
              total_files: 3,
              accepted_files: 2,
              truncated_files: 1,
              total_patch_bytes: 2048,
              complete: false,
              skipped_files: [
                {
                  path: "package-lock.json",
                  reason: "excluded_file",
                },
              ],
              chunk_count: 4,
            },
          },
        }),
    );

    await page.goto(prDetailPath);

    await page.getByRole("button", {
      name: "Prepare review",
      exact: true,
    }).click();

    await expect(
      page.getByText("Partial diff preparation", {
        exact: true,
      }),
    ).toBeVisible();

    await expect(
      page.getByText("package-lock.json"),
    ).toBeVisible();

    await expect(
      page.getByText(
        "Excluded generated or dependency file",
      ),
    ).toBeVisible();

    await expect(
      page.getByText(
        /1 file\(s\) contain potentially incomplete diffs/,
      ),
    ).toBeVisible();

    await expect(
      page.getByText("2.00 KiB", {
        exact: true,
      }),
    ).toBeVisible();

    await expect(
      page.getByRole("button", {
        name: "Start AI review",
      }),
    ).toBeDisabled();

    expect(unexpectedWrites).toHaveLength(0);
  },
);

test(
  "preparation failure preserves changed files and supports retry",
  async ({ page }) => {
    const { unexpectedWrites } =
      await mockPRPreparation(page);

    let attempts = 0;

    await page.route(
      "**/backend/api/v1/reviews/prepare-pr",
      async (route) => {
        attempts += 1;

        if (attempts === 1) {
          await route.fulfill({
            status: 409,
            json: {
              detail:
                "Pull request changed during preparation",
            },
          });

          return;
        }

        await route.fulfill({
          json: preparationResponse,
        });
      },
    );

    await page.goto(prDetailPath);

    await page.getByRole("button", {
      name: "Prepare review",
      exact: true,
    }).click();

    await expect(
      page.getByText(
        "Pull request changed during preparation",
        { exact: true },
      ),
    ).toBeVisible();

    await expect(
      page.getByText("src/guard.ts"),
    ).toBeVisible();

    await expect(
      page.getByRole("heading", {
        name: "Review preparation summary",
      }),
    ).toHaveCount(0);

    await page.getByRole("button", {
      name: "Try again",
    }).click();

    await expect(
      page.getByRole("heading", {
        name: "Review preparation summary",
      }),
    ).toBeVisible();

    expect(attempts).toBe(2);
    expect(unexpectedWrites).toHaveLength(0);
  },
);

test(
  "duplicate preparation clicks do not submit duplicate requests",
  async ({ page }) => {
    const { unexpectedWrites } =
      await mockPRPreparation(page);

    let attempts = 0;
    let releaseResponse: () => void = () => {};

    const responseGate = new Promise<void>(
      (resolve) => {
        releaseResponse = resolve;
      },
    );

    await page.route(
      "**/backend/api/v1/reviews/prepare-pr",
      async (route) => {
        attempts += 1;

        await responseGate;

        await route.fulfill({
          json: preparationResponse,
        });
      },
    );

    await page.goto(prDetailPath);

    const prepareButton = page.getByRole(
      "button",
      {
        name: "Prepare review",
        exact: true,
      },
    );

    try {
      await prepareButton.evaluate((button) => {
        const element =
          button as HTMLButtonElement;

        element.click();
        element.click();
      });

      await expect.poll(
        () => attempts,
      ).toBe(1);

      await expect(
        page.getByRole("button", {
          name: "Preparing review...",
          exact: true,
        }),
      ).toBeDisabled();
    } finally {
      releaseResponse();
    }

    await expect(
      page.getByRole("heading", {
        name: "Review preparation summary",
      }),
    ).toBeVisible();

    expect(attempts).toBe(1);
    expect(unexpectedWrites).toHaveLength(0);
  },
);

test(
  "preparation displays existing review without creating a new one",
  async ({ page }) => {
    const { unexpectedWrites } =
      await mockPRPreparation(page);

    const existingReviewId =
      "550e8400-e29b-41d4-a716-446655440012";

    await page.route(
      "**/backend/api/v1/reviews/prepare-pr",
      (route) =>
        route.fulfill({
          json: {
            ...preparationResponse,
            existing_review_id: existingReviewId,
            existing_review_status: "completed",
          },
        }),
    );

    await page.goto(prDetailPath);

    await page.getByRole("button", {
      name: "Prepare review",
      exact: true,
    }).click();

    await expect(
      page.getByRole("heading", {
        name: "Existing review",
      }),
    ).toBeVisible();

    await expect(
      page.getByText("Status: completed"),
    ).toBeVisible();

    await expect(
      page.getByRole("link", {
        name: "View existing review",
      }),
    ).toHaveAttribute(
      "href",
      `/reviews/${existingReviewId}`,
    );

    await expect(
      page.getByRole("button", {
        name: "Start AI review",
      }),
    ).toBeDisabled();

    expect(unexpectedWrites).toHaveLength(0);
  },
);

test("pull request and detail routes handle malformed identifiers and authorization errors", async ({ page }) => {
  await mockAuthenticatedSession(page);
  await page.goto("/pull-requests/owner/repository/not-a-number");
  await expect(page.locator("main [role=alert]")).toContainText(
    "Pull request path is invalid",
  );

  await page.route("**/backend/api/v1/pull-requests/owner/repository/2/files", (route) =>
    route.fulfill({
      status: 403,
      contentType: "application/json",
      body: JSON.stringify({
        error: { code: "http_error", message: "Forbidden", request_id: "route-test" },
      }),
    }),
  );
  await page.goto("/pull-requests/owner/repository/2");
  await expect(page.locator("main [role=alert]")).toContainText("Forbidden");
  await expect(page.getByRole("button", { name: "Start AI review" })).toHaveCount(0);
  await expect(
  page.getByRole("button", {
    name: "Prepare review",
    exact: true,
  }),
).toHaveCount(0);
  await page.goto("/reviews/not-a-uuid");
  await expect(page.locator("main [role=alert]")).toContainText(
    "Review identifier is invalid",
  );
  await page.goto("/findings/not-a-uuid");
  await expect(page.locator("main [role=alert]")).toContainText(
    "Finding identifier is invalid",
  );
});

test("review and finding detail routes load owned records and reject unauthorized records", async ({ page }) => {
  await mockAuthenticatedSession(page);
  const reviewId = "550e8400-e29b-41d4-a716-446655440000";
  const findingId = "550e8400-e29b-41d4-a716-446655440001";
  const unauthorizedId = "550e8400-e29b-41d4-a716-446655440002";
  const forbidden = {
    error: { code: "http_error", message: "Forbidden", request_id: "route-test" },
  };

  await page.route("**/backend/api/v1/reviews/**", async (route) => {
    const pathname = new URL(route.request().url()).pathname;
    if (pathname === `/backend/api/v1/reviews/${unauthorizedId}`) {
      await route.fulfill({ status: 403, json: forbidden });
    } else if (pathname.endsWith("/findings")) {
      await route.fulfill({ json: [] });
    } else {
      await route.fulfill({
        json: { review_id: reviewId, status: "completed", quality_score: 94 },
      });
    }
  });
  await page.route("**/backend/api/v1/findings/**", async (route) => {
    const pathname = new URL(route.request().url()).pathname;
    if (pathname.endsWith(unauthorizedId)) {
      await route.fulfill({ status: 403, json: forbidden });
      return;
    }
    await route.fulfill({
      json: {
        id: findingId,
        title: "Input validation",
        description: "Validate the input before use.",
        severity: "high",
        category: "validation",
      },
    });
  });

  await page.goto(`/reviews/${reviewId}`);
  await expect(page.getByText("AI review", { exact: true })).toBeVisible();
  await expect(page.getByText("94", { exact: true })).toBeVisible();
  await page.goto(`/reviews/${unauthorizedId}`);
  await expect(page.locator("main [role=alert]")).toContainText("Forbidden");

  await page.goto(`/findings/${findingId}`);
  await expect(page.getByRole("heading", { name: "Input validation" })).toBeVisible();
  await expect(page.getByText("Validate the input before use.")).toBeVisible();
  await page.goto(`/findings/${unauthorizedId}`);
  await expect(page.locator("main [role=alert]")).toContainText("Forbidden");
});

test("capture landing and authentication screenshots", async ({ page }) => {
  await page.goto("/");
  await page.screenshot({
    path: "test-results/codeguard-landing.png",
    fullPage: true,
  });
  await page.goto("/login");
  await page.screenshot({
    path: "test-results/codeguard-login.png",
    fullPage: true,
  });
  await page.goto("/overview");
  await page.screenshot({
    path: "test-results/codeguard-overview-empty.png",
    fullPage: true,
  });
});
