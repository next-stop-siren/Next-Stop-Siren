import { defineConfig } from '@playwright/test'
export default defineConfig({
  testDir: '.',
  testMatch: 'operator.spec.ts',
  use: { baseURL: process.env.OPS_BROWSER_URL, browserName: 'chromium' },
  reporter: 'list',
  outputDir: process.env.OPS_BROWSER_RESULTS ?? 'test-results/operator',
  retries: 0,
  workers: 1,
})
