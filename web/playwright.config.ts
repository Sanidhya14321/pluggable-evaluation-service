/**
 * End-to-end tests against a real, seeded stack (scripts/e2e/seed.py: echo targets, a real
 * release, a draft with an unreviewed case). No LLM, no network.
 *   npm run build && npm run e2e
 * Locally it uses the installed Chrome (E2E_CHANNEL=chrome, default); CI installs Chromium.
 */
import { defineConfig, devices } from "@playwright/test";
import { existsSync } from "node:fs";
import { resolve } from "node:path";

const repo = resolve(import.meta.dirname, "..");
const venv = resolve(repo, ".venv/bin/python");
const python = process.env.E2E_PYTHON ?? (existsSync(venv) ? venv : "python3");
const state = resolve(repo, ".cache/e2e");
const API_PORT = 8790;
const WEB_PORT = 3790;
const ECHO_PORT = 8797; // a live echo target for the /evaluate spec (the seed's targets stop)
const BFF = "e2e-bff-secret-0123456789abcdef0123456789";

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  use: {
    baseURL: `http://127.0.0.1:${WEB_PORT}`,
    trace: "retain-on-failure",
    ...(process.env.CI ? {} : { channel: process.env.E2E_CHANNEL ?? "chrome" }),
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] }, testIgnore: /layout\.spec/ },
    { name: "mobile", use: { viewport: { width: 375, height: 800 }, isMobile: true, hasTouch: true }, testMatch: /layout\.spec/ },
  ],
  webServer: [
    {
      command:
        `${python} scripts/e2e/seed.py --db ${state}/e2e.db --testsets ${state}/testsets && ` +
        `${python} -m uvicorn evalcore.api:create_app --factory --port ${API_PORT} --log-level warning`,
      cwd: repo,
      url: `http://127.0.0.1:${API_PORT}/health`,
      reuseExistingServer: false,
      timeout: 120_000,
      env: {
        PYTHONPATH: repo,
        DATABASE_URL: `sqlite:///${state}/e2e.db`,
        EVAL_TESTSETS_DIR: `${state}/testsets`,
        EVAL_BFF_SECRET: BFF,
        EVAL_REVIEWERS: "rita",
        EVAL_RUNNERS: "rory",
        EVAL_TARGET_ALLOWLIST: `http://127.0.0.1:${ECHO_PORT}`,
        EVAL_PUBLIC_READ: "1",
        EVAL_ENV: "dev",
      },
    },
    {
      command: `${python} -m uvicorn --app-dir apps/echo_target main:app --port ${ECHO_PORT} --log-level warning`,
      cwd: repo,
      url: `http://127.0.0.1:${ECHO_PORT}/health`,
      reuseExistingServer: false,
      timeout: 60_000,
      env: { ECHO_VERSION: "1.0.0" },
    },
    {
      command: `npx next start --port ${WEB_PORT}`,
      url: `http://127.0.0.1:${WEB_PORT}/playground`,
      reuseExistingServer: false,
      timeout: 120_000,
      env: {
        EVALCORE_URL: `http://127.0.0.1:${API_PORT}`,
        ASSISTANT_URL: "http://127.0.0.1:9",
        EVAL_BFF_SECRET: BFF,
        AUTH_SECRET: "e2e-auth-secret-0123456789abcdef0123456789abcdef",
        AUTH_URL: `http://127.0.0.1:${WEB_PORT}`,
        E2E_DEV_LOGIN: "1",
      },
    },
  ],
});
