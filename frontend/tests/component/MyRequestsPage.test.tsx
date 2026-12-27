import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ServiceRequestSummary } from '../../src/features/requester/types'
import { expect, it, vi } from 'vitest'
import { getMyRequests } from '../../src/features/requester/api/requesterApi'
import MyRequestsPage from '../../src/features/requester/pages/MyRequestsPage'
import { ApiError } from '../../src/services/apiClient'
import { renderPage } from './renderPage'

function openRequests() {
  renderPage(<MyRequestsPage />, '/organizations/:organizationSlug/requests')
}

it('shows a loading status while requests are pending', async () => {
  vi.mocked(getMyRequests).mockReturnValueOnce(new Promise(() => {}))
  openRequests()

  expect(await screen.findByRole('status')).toHaveTextContent('Loading your requests')
  await waitFor(() => {
  expect(getMyRequests).toHaveBeenCalledWith('fontys', expect.any(AbortSignal))
})
})

it('shows the empty state after receiving an empty list', async () => {
  vi.mocked(getMyRequests).mockResolvedValueOnce([])
  openRequests()

  expect(await screen.findByRole('heading', { name: 'No requests yet' })).toBeVisible()
  expect(screen.queryByText(/loading your requests/i)).not.toBeInTheDocument()
})

it('reports a failed request and offers a retry', async () => {
  vi.mocked(getMyRequests).mockRejectedValueOnce(new ApiError(500, null))
  openRequests()
  await waitFor(() => {
  expect(screen.getByRole('alert')).toHaveTextContent(
    'We could not load your requests',
  )
})
  expect(screen.getByRole('button', { name: 'Try again' })).toBeEnabled()
})

const ticket: ServiceRequestSummary = {
  reference: 'ad9f6091-8548-49b8-84a7-dba67b0fd925',
  title: 'Campus network connection',
  service_name: 'Network support',
  assigned_team_name: 'ISSD',
  current_status: 'QUEUED',
  submitted_at: '2026-01-01T10:00:00Z',
  updated_at: '2026-01-01T10:01:00Z',
}

it('shows the request title, status and assigned team in history', async () => {
  vi.mocked(getMyRequests).mockResolvedValueOnce([ticket])
  openRequests()
  expect(await screen.findByRole('heading', { name: ticket.title })).toBeVisible()
  expect(screen.getByText('Queued')).toBeVisible()
  expect(screen.getByText('ISSD')).toBeVisible()
})

it('replaces the error with request history after a successful retry', async () => {
  const user = userEvent.setup()
  vi.mocked(getMyRequests)
    .mockRejectedValueOnce(new ApiError(500, null))
    .mockResolvedValueOnce([ticket])
  openRequests()
  await user.click(await screen.findByRole('button', { name: 'Try again' }))
  expect(await screen.findByRole('heading', { name: ticket.title })).toBeVisible()
  expect(getMyRequests).toHaveBeenCalledTimes(2)
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

it('shows an access warning instead of a retry when membership is revoked', async () => {
  vi.mocked(getMyRequests).mockRejectedValueOnce(new ApiError(403, null))
  openRequests()
  await waitFor(() => {
  expect(screen.getByRole('alert')).toHaveTextContent(/organization access/i)
})
  expect(screen.queryByRole('button', { name: 'Try again' })).not.toBeInTheDocument()
  expect(screen.queryByRole('region', { name: 'Your request history' })).not.toBeInTheDocument()
})
