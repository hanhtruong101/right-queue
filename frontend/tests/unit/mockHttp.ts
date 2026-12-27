import { beforeEach, vi } from 'vitest'

export const base = 'https://rightqueue.test/api'
export const http = vi.fn<typeof fetch>()

beforeEach(() => {
  // Each test imports the client after setup to start with an empty CSRF cache.
  vi.resetModules()
  vi.stubEnv('VITE_API_BASE_URL', base + '/')
  vi.stubGlobal('fetch', http.mockReset())
})
