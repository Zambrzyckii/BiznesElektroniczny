import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testIgnore: 'checks/**',
  retries: 0,
  globalTimeout: 5 * 60_000,
  timeout: 5 * 60_000,
  expect: {
    timeout: 10_000,
  },
  reporter: [
    ['list'],
    ['html', { open: 'never' }],
    ['junit', { outputFile: 'test-results/junit.xml' }],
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
