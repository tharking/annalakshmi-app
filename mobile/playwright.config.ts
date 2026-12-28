import { defineConfig } from '@playwright/test';

// Phase 1 web smoke (issue #2): Expo-web export against a local
// fictional-seed backend. CI starts both servers; locally set
// E2E_BASE_URL to the served export (default below).
export default defineConfig({
  testDir: './e2e',
  timeout: 60_000,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? 'github' : 'list',
  use: {
    baseURL: process.env.E2E_BASE_URL ?? 'http://127.0.0.1:4173',
    trace: 'retain-on-failure',
  },
});
