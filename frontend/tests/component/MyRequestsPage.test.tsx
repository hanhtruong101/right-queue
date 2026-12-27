import { screen, waitFor } from '@testing-library/react'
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
  expect(getMyRequests).toHaveBeenCalledWith('fontys', expect.any(AbortSignal))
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
