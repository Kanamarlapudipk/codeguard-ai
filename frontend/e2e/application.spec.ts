import { expect, test } from "@playwright/test";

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
