import {defineConfig} from '@playwright/test'

const frontedUrl = 'http://localhost:5173'

export default defineConfig({
    testDir: './tests/e2e',

    use: {
        baseURL: frontedUrl,
        browserName: 'chromium',
    },
    
    webServer: {
        command: 'npm run dev -- --host localhost --port 5173 --strictPort',
        url: frontedUrl,
        reuseExistingServer: false,
        env: {
            VITE_API_BASE_URL: 'http://localhost:8000/api',
        },
    },
})