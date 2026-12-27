import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: './tests/node',
  reporter: [['list']],
  // Trial (Playwright 1.66): keep the usual single retry for any failure,
  // allow one extra retry only for browser/worker infrastructure crashes,
  // and queue retries behind tests that have not run yet so a job timeout
  // cannot starve first attempts. Assertion failures keep count 1.
  retries: process.env.CI
    ? [
        { count: 1 },
        { count: 2, condition: /Target crashed|worker process exited unexpectedly/ },
      ]
    : 0,
  retryStrategy: 'deferred',
  use: { trace: 'on-first-retry', screenshot: 'only-on-failure', video: 'retain-on-failure' },
  projects: [
    { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
    { name: 'firefox', use: { ...devices['Desktop Firefox'] } },
    { name: 'webkit', use: { ...devices['Desktop Safari'] } },
    { name: 'mobile-chromium', use: { ...devices['Pixel 7'] } },
    { name: 'mobile-webkit', use: { ...devices['iPhone 13'] } },
  ],
});
