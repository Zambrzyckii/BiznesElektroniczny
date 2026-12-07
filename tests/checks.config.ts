import { defineConfig, devices } from '@playwright/test';

// Pre-acceptance checks (W3 metrics). They run separately from the E2E scenario,
// so a failing check never breaks the W4 test run: npm run checks
export default defineConfig({
  testDir: './checks',
  timeout: 10 * 60_000,
  reporter: [
    ['list'],
    ['html', { open: 'never', outputFolder: 'playwright-report/checks' }],
    ['junit', { outputFile: 'test-results/checks-junit.xml' }],
  ],
  use: {
    baseURL: process.env.BASE_URL || 'https://localhost',
    headless: true,
    ignoreHTTPSErrors: true,
    screenshot: 'only-on-failure',
    actionTimeout: 15_000,
    navigationTimeout: 30_000,
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'] },
    },
  ],
});
