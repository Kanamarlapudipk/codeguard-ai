import { defineConfig, devices } from "@playwright/test";

const testPort = 3001;
const baseURL = `http://127.0.0.1:${testPort}`;

export default defineConfig({
  testDir: "./e2e",
  timeout: 30_000,
  fullyParallel: false,
  retries: 0,
  reporter: "list",

  use: {
    baseURL,
    trace: "retain-on-failure",
  },

  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
      },
    },
  ],

  webServer: [
    {
      command: `npm run dev -- --hostname 127.0.0.1 --port ${testPort}`,
      url: baseURL,
      reuseExistingServer: false,
      timeout: 120_000,

      env: {
        API_BASE_URL: "http://127.0.0.1:8000",
        NEXT_PUBLIC_API_BASE_URL: "/backend",
      },
    },
  ],
});