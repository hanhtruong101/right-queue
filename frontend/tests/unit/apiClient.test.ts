import { expect, it } from 'vitest'
import { base, http } from './mockHttp'

it('reads JSON with session credentials and no CSRF request for GET', async () => {
  const { apiRequest } = await import('../../src/services/apiClient')
  http.mockResolvedValueOnce(Response.json([{ id: 1 }]))
  await expect(apiRequest('/items/')).resolves.toEqual([{ id: 1 }])
  expect(http).toHaveBeenCalledTimes(1)
  const [url, options] = http.mock.calls[0]
  expect(url).toBe(base + '/items/')
  expect(options).toMatchObject({ method: 'GET', credentials: 'include' })
  const headers = new Headers(options?.headers)
  expect(headers.get('Accept')).toBe('application/json')
  expect(headers.has('X-CSRFToken')).toBe(false)
})

it('fetches a CSRF token once and reuses it for subsequent writes', async () => {
  const { apiRequest } = await import('../../src/services/apiClient')
  http.mockResolvedValueOnce(Response.json({ csrf_token: 'token' }))
    .mockResolvedValueOnce(Response.json({ id: 1 }, { status: 201 }))
    .mockResolvedValueOnce(Response.json({ id: 1 }))
  const body = JSON.stringify({ title: 'Network issue' })
  await expect(apiRequest('/items/', { method: 'post', body })).resolves.toEqual({ id: 1 })
  await apiRequest('/items/1/', { method: 'PATCH', body })
  expect(http).toHaveBeenCalledTimes(3)
  expect(http).toHaveBeenNthCalledWith(1, base + '/auth/csrf/',
    expect.objectContaining({ credentials: 'include' }))
  expect(http.mock.calls[1][1]?.method).toBe('POST')
  for (const [, options] of http.mock.calls.slice(1)) {
    expect(options).toMatchObject({ credentials: 'include', body })
    const headers = new Headers(options?.headers)
    expect(headers.get('Content-Type')).toBe('application/json')
    expect(headers.get('X-CSRFToken')).toBe('token')
  }
})

it('stops a write when CSRF retrieval fails', async () => {
  const { apiRequest } = await import('../../src/services/apiClient')
  http.mockResolvedValueOnce(new Response('Unavailable', { status: 503 }))
  await expect(apiRequest('/items/', { method: 'POST' })).rejects.toMatchObject({
    status: 503, data: 'Unavailable',
  })
  expect(http).toHaveBeenCalledTimes(1)
})

it('accepts a 204 response without parsing JSON', async () => {
  const { apiRequest } = await import('../../src/services/apiClient')
  http.mockResolvedValueOnce(new Response(null, { status: 204 }))
  await expect(apiRequest('/items/')).resolves.toBeUndefined()
})

it.each([400, 403])('preserves the HTTP %i error and response data', async status => {
  const { apiRequest, ApiError } = await import('../../src/services/apiClient')
  const data = { detail: 'Request rejected' }
  http.mockResolvedValueOnce(Response.json(data, { status }))
  const result = apiRequest('/items/')
  await expect(result).rejects.toBeInstanceOf(ApiError)
  await expect(result).rejects.toMatchObject({ status, data })
})

it('reports HTTP 500 even when the response is not JSON', async () => {
  const { apiRequest } = await import('../../src/services/apiClient')
  http.mockResolvedValueOnce(new Response('Server error', { status: 500 }))
  await expect(apiRequest('/items/')).rejects.toMatchObject({ status: 500, data: null })
})
