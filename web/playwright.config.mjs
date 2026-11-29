import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  use: { baseURL: "http://localhost:3000" },
  webServer: {
    command: "npm run start",
    url: "http://localhost:3000/api/health",
    timeout: 90_000,
    reuseExistingServer: false,
    env: {
      EVAL_WEB_LOCAL: "1",
      NEXT_PUBLIC_API_BASE_URL: process.env.EVAL_TEST_API || "http://127.0.0.1:8000",
      NEXTAUTH_URL: "http://localhost:3000",
      NEXTAUTH_SECRET: "ci-only-session-secret-for-playwright",
      GITHUB_REVIEWER_IDS: "ci-reviewer",
    },
  },
});
