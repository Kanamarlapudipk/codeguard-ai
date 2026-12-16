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

test("pull request routes from both pages load files and start reviews only on request", async ({ page }) => {
  await mockAuthenticatedSession(page);
  const repository = {
    id: "personal-repository",
    name: "codeguard-ai",
    full_name: "Kanamarlapudipk/codeguard-ai",
    default_branch: "main",
    private: false,
  };
  const pullRequest = {
    id: "saved-pr-2",
    number: 2,
    title: "Fix route parsing",
    state: "open",
    repository_name: repository.full_name,
  };
  let reviewRequestBody: Record<string, unknown> | null = null;

  await page.route("**/backend/api/v1/repositories", (route) =>
    route.fulfill({ json: [repository] }),
  );
  await page.route("**/backend/api/v1/repositories/Kanamarlapudipk/codeguard-ai", (route) =>
    route.fulfill({ json: repository }),
  );
  await page.route("**/backend/api/v1/pull-requests/**", async (route) => {
    const url = new URL(route.request().url());
    if (route.request().method() === "POST" && url.pathname.endsWith("/sync")) {
      await route.fulfill({ json: { created: 0, updated: 1, count: 1 } });
      return;
    }
    if (url.pathname.endsWith("/files")) {
      await route.fulfill({
        json: [{ path: "src/guard.ts", lines: [{ content: "return input != null;" }] }],
      });
      return;
    }
    await route.fulfill({ json: [pullRequest] });
  });
  await page.route("**/backend/api/v1/reviews", async (route) => {
    if (route.request().method() === "POST") {
      reviewRequestBody = route.request().postDataJSON() as Record<string, unknown>;
      await route.fulfill({
        json: {
          review_id: "550e8400-e29b-41d4-a716-446655440000",
          status: "pending",
        },
      });
      return;
    }
    await route.fulfill({ json: [] });
  });

  await page.goto("/repositories/Kanamarlapudipk/codeguard-ai");
  const repositoryPrLink = page.getByRole("link", { name: /#2 Fix route parsing/ });
  await expect(repositoryPrLink).toHaveAttribute(
    "href",
    "/pull-requests/Kanamarlapudipk/codeguard-ai/2",
  );

  await page.goto("/pull-requests");
  const listPrLink = page.getByRole("link", { name: /#2 Fix route parsing/ });
  await expect(listPrLink).toHaveAttribute(
    "href",
    "/pull-requests/Kanamarlapudipk/codeguard-ai/2",
  );
  await listPrLink.click();
  await expect(page.getByRole("heading", { name: "Pull request #2" })).toBeVisible();
  await expect(page.getByText("src/guard.ts")).toBeVisible();
  expect(reviewRequestBody).toBeNull();

  await page.getByRole("button", { name: "Start AI review" }).click();
  await expect(page).toHaveURL(/\/progress\?review=550e8400-e29b-41d4-a716-446655440000$/);
  expect(reviewRequestBody).toMatchObject({
    repository_id: "Kanamarlapudipk/codeguard-ai",
    pull_request_id: "2",
    idempotency_key: "github-pr:Kanamarlapudipk/codeguard-ai:2",
  });

  await page.goto(`/pull-requests/${encodeURIComponent("Kanamarlapudipk/codeguard-ai/2")}`);
  await expect(page.getByRole("heading", { name: "Pull request #2" })).toBeVisible();
});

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
