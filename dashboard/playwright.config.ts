import { defineConfig } from "@playwright/test";

const PORT = 9478;

// Drives the packaged dashboard against the real server and a temporary copy of the demo merchant.
export default defineConfig({
  testDir: "e2e",
  timeout: 120_000,
  retries: 0,
  use: { baseURL: `http://127.0.0.1:${PORT}`, trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { browserName: "chromium" } }],
  webServer: {
    command: `${process.env.STATEGUARD_PYTHON ?? "../.venv/bin/python"} ../scripts/serve_demo.py naive_fix --port ${PORT}`,
    url: `http://127.0.0.1:${PORT}/api/v1/project`,
    timeout: 60_000,
    env: { PYTHONPATH: "../src" },
    gracefulShutdown: { signal: "SIGTERM", timeout: 10_000 },
  },
});
