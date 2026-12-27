import { defineConfig } from '@playwright/test'

const externalUrl = process.env.E2E_BASE_URL
const localUrl = 'http://localhost:5173'

export default defineConfig({
  testDir: './tests/e2e',
  use: {
    baseURL: externalUrl || localUrl,
    browserName: 'chromium',
  },
  // Compose serves the built frontend through Nginx. Local runs still start Vite.
  webServer: externalUrl ? undefined : {
    command: 'npm run dev -- --host localhost --port 5173 --strictPort',
    url: localUrl,
    reuseExistingServer: false,
    env: {
      VITE_API_BASE_URL: 'http://localhost:8000/api',
    },
  },
})
