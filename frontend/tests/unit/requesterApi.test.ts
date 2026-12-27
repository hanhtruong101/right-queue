import { expect, it } from 'vitest'
import { base, http } from './mockHttp'

it.each([
  ['getMyRequests', 'requests'],
  ['getOrganizationServices', 'services'],
] as const)('%s encodes the organization and forwards cancellation', async (method, endpoint) => {
  const api = await import('../../src/features/requester/api/requesterApi')
  const { signal } = new AbortController()
  http.mockResolvedValueOnce(Response.json([]))
  await expect(api[method]('campus/east', signal)).resolves.toEqual([])
  const [url, options] = http.mock.calls[0]
  expect(url).toBe(base + '/organizations/campus%2Feast/' + endpoint + '/')
  expect(options?.method).toBe('GET')
  expect(options?.signal).toBe(signal)
})

it('posts only the title and description to the selected organization', async () => {
  const { createServiceRequest } = await import('../../src/features/requester/api/requesterApi')
  const payload = { title: 'Network issue', description: 'Cannot connect', assigned_team: 42 }
  http.mockResolvedValueOnce(Response.json({ csrf_token: 'token' }))
    .mockResolvedValueOnce(Response.json({ reference: 'ticket-1' }, { status: 201 }))
  await expect(createServiceRequest('fontys', payload)).resolves.toEqual({ reference: 'ticket-1' })
  const [url, options] = http.mock.calls[1]
  expect(url).toBe(base + '/organizations/fontys/requests/')
  expect(options?.method).toBe('POST')
  expect(JSON.parse(String(options?.body))).toEqual({
    title: payload.title, description: payload.description,
  })
})
