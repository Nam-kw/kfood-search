import { defineConfig, devices } from "@playwright/test";

const port = Number(process.env.PORT ?? 3000);
const localURL = `http://127.0.0.1:${port}`;

// E2E_BASE_URL이 있으면 이미 떠 있는 대상(배포된 도메인)을 검사하고 서버를 띄우지 않습니다.
const externalTarget = process.env.E2E_BASE_URL;

export default defineConfig({
  testDir: "e2e",
  timeout: 45_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["github"], ["list"]] : [["list"]],
  use: {
    baseURL: externalTarget ?? localURL,
    trace: "on-first-retry",
    navigationTimeout: 30_000
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  // 서버 기동·종료를 Playwright가 관리해 CI 종료 후 프로세스가 남지 않게 합니다.
  webServer: externalTarget
    ? undefined
    : {
        command: "npm start",
        url: localURL,
        reuseExistingServer: !process.env.CI,
        timeout: 180_000,
        stdout: "pipe",
        stderr: "pipe"
      }
});
