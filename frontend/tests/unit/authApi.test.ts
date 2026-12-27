import { expect, it } from 'vitest'
import { base, http } from './mockHttp'

it('loads the current session user', async () => {
  const { getCurrentUser } = await import('../../src/features/authentication/api/authApi')
  http.mockResolvedValueOnce(Response.json({ username: 'student' }))
  await expect(getCurrentUser()).resolves.toEqual({ username: 'student' })
  expect(http).toHaveBeenCalledWith(base + '/auth/me/',
    expect.objectContaining({ method: 'GET', credentials: 'include' }))
})

it('refreshes the token after login and uses the rotated token for logout', async () => {
  const { login, logout } = await import('../../src/features/authentication/api/authApi')
  const credentials = { username: 'student', password: 'test-only' }
  http.mockResolvedValueOnce(Response.json({ csrf_token: 'before' }))
    .mockResolvedValueOnce(Response.json({ username: 'student' }))
    .mockResolvedValueOnce(Response.json({ csrf_token: 'after' }))
    .mockResolvedValueOnce(new Response(null, { status: 204 }))
  await expect(login(credentials)).resolves.toEqual({ username: 'student' })
  await logout()
  expect(http.mock.calls.map(([url]) => url)).toEqual([
    base + '/auth/csrf/', base + '/auth/login/', base + '/auth/csrf/', base + '/auth/logout/',
  ])
  const loginOptions = http.mock.calls[1][1]
  const logoutOptions = http.mock.calls[3][1]
  expect(loginOptions).toMatchObject({ method: 'POST', body: JSON.stringify(credentials) })
  expect(new Headers(loginOptions?.headers).get('X-CSRFToken')).toBe('before')
  expect(logoutOptions?.method).toBe('POST')
  expect(new Headers(logoutOptions?.headers).get('X-CSRFToken')).toBe('after')
})

it('propagates a rejected login without refreshing the token again', async () => {
  const { login } = await import('../../src/features/authentication/api/authApi')
  http.mockResolvedValueOnce(Response.json({ csrf_token: 'before' }))
    .mockResolvedValueOnce(Response.json({}, { status: 401 }))
  await expect(login({ username: 'student', password: 'wrong' })).rejects.toMatchObject({ status: 401 })
  expect(http).toHaveBeenCalledTimes(2)
})
