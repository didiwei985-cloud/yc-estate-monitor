import { defineConfig, devices } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  timeout: 30_000,
  workers: 1,
  outputDir: 'test-results',
  reporter: [['list'], ['html', {open:'never'}]],
  use: {baseURL: process.env.ESTATE_TEST_URL || 'http://127.0.0.1:17941', screenshot:'only-on-failure'},
  projects: [
    {name:'desktop Chromium',use:{ ...devices['Desktop Chrome'],browserName:'chromium' }},
    {name:'iPhone WebKit',use:{ ...devices['iPhone 15'],browserName:'webkit' }},
  ],
})
