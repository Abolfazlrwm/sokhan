import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { defineConfig, devices } from "@playwright/test";

// End-to-end tests drive the real dashboard against the real API (with the
// deterministic fake speech engine, see scripts/e2e_backend.py). Build the
// dashboard with API_PROXY_TARGET pointing at the E2E API first:
//   API_PROXY_TARGET=http://127.0.0.1:8765 npm run build && npm run e2e
// Locally the installed Microsoft Edge is used; CI installs Chromium.
// E2E_API_PORT / E2E_WEB_PORT move the servers when the defaults are taken
// (build with API_PROXY_TARGET pointing at the same API port).
const API_PORT = Number(process.env.E2E_API_PORT || 8765);
const WEB_PORT = Number(process.env.E2E_WEB_PORT || 3100);
const python = process.env.E2E_PYTHON || "python";
const local = !process.env.CI;
// The E2E API's data directory. The email tests read the messages it
// writes into <dir>/mail-outbox (MAIL_BACKEND=file). Set once here, in the
// runner process: the test workers inherit it.
process.env.SOKHAN_E2E_DATA ||= mkdtempSync(join(tmpdir(), "sokhan-e2e-"));

export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  expect: { timeout: 15_000 },
  retries: local ? 0 : 1,
  // One API process with one SQLite file serves every test: parallel
  // workers made concurrent writes collide (a flaky 500 on upload), so the
  // suite runs serially everywhere, as it already does on 2-core CI.
  workers: 1,
  reporter: local ? "list" : [["github"], ["html", { open: "never" }]],
  use: {
    baseURL: `http://127.0.0.1:${WEB_PORT}`,
    trace: "retain-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"], ...(local ? { channel: "msedge" } : {}) },
    },
  ],
  webServer: [
    {
      command: `"${python}" ../scripts/e2e_backend.py`,
      url: `http://127.0.0.1:${API_PORT}/healthz`,
      env: {
        SOKHAN_E2E_PORT: String(API_PORT),
        SOKHAN_E2E_DATA: process.env.SOKHAN_E2E_DATA,
        MAIL_BACKEND: "file",
        WEB_BASE_URL: `http://127.0.0.1:${WEB_PORT}`,
      },
      reuseExistingServer: local,
      timeout: 120_000,
    },
    {
      command: `npx next start -p ${WEB_PORT}`,
      url: `http://127.0.0.1:${WEB_PORT}/en/login`,
      reuseExistingServer: local,
      timeout: 120_000,
    },
  ],
});
