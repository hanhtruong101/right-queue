import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import { createServiceRequest } from '../../src/features/requester/api/requesterApi'
import NewRequestPage from '../../src/features/requester/pages/NewRequestPage'
import { ApiError } from '../../src/services/apiClient'
import { renderPage } from './renderPage'

const request = { title: 'Wi-Fi issue', description: 'My laptop cannot connect.' }

async function fillForm(values = request) {
  const user = userEvent.setup()
  renderPage(<NewRequestPage />, '/organizations/:organizationSlug/requests/new')
  const title = await screen.findByRole('textbox', { name: 'Title' })
  const description = screen.getByRole('textbox', { name: 'Description' })
  await user.type(title, values.title)
  await user.type(description, values.description)
  const submit = screen.getByRole('button', { name: 'Submit request' })
  return { user, title, description, submit }
}

it('blocks a short title and blank description before calling the API', async () => {
  const { user, title, description, submit } = await fillForm({ title: 'Help', description: '   ' })
  await user.click(submit)

  expect(title).toHaveAccessibleDescription(/enter a title containing at least 5 characters/i)
  expect(description).toHaveAccessibleDescription(/enter a description of your request/i)
  expect(createServiceRequest).not.toHaveBeenCalled()
})

it('disables submission while the API call is pending', async () => {
  vi.mocked(createServiceRequest).mockReturnValueOnce(new Promise(() => {}))
  const { user, submit } = await fillForm()
  await user.click(submit)

  expect(screen.getByRole('button', { name: /submitting/i })).toBeDisabled()
  await user.click(submit)
  expect(createServiceRequest).toHaveBeenCalledTimes(1)
  expect(createServiceRequest).toHaveBeenCalledWith('fontys', request)
})

it('preserves both fields and enables retry after a failed submission', async () => {
  vi.mocked(createServiceRequest).mockRejectedValueOnce(new ApiError(500, null))
  const { user, title, description, submit } = await fillForm()
  await user.click(submit)

  expect(await screen.findByRole('alert')).toHaveTextContent('could not submit your request')
  expect(title).toHaveValue(request.title)
  expect(description).toHaveValue(request.description)
  expect(submit).toBeEnabled()
})

const submitted = {
  ...request,
  reference: '80d65bd3-868d-45ee-a24b-88620605f734',
  submitted_at: '2026-01-01T10:00:00Z',
}

it('confirms the submitted ticket with its reference, service, team and status', async () => {
  vi.mocked(createServiceRequest).mockResolvedValueOnce({
    ...submitted, service: 1, service_name: 'Network support',
    assigned_team: 2, assigned_team_name: 'ISSD', current_status: 'QUEUED',
  })
  const { user, submit } = await fillForm()
  await user.click(submit)
  expect(await screen.findByRole('heading', { name: 'Request submitted' })).toBeVisible()
  expect(screen.getByText(submitted.reference)).toBeVisible()
  expect(screen.getByText(request.title)).toBeVisible()
  expect(screen.getByText('Network support')).toBeVisible()
  expect(screen.getByText('ISSD')).toBeVisible()
  expect(screen.getByText('Queued')).toBeVisible()
})

it('explains manual review when a submitted request has no assigned team', async () => {
  vi.mocked(createServiceRequest).mockResolvedValueOnce({
    ...submitted, service: null, service_name: null,
    assigned_team: null, assigned_team_name: null, current_status: 'PENDING_TRIAGE',
  })
  const { user, submit } = await fillForm()
  await user.click(submit)
  expect(await screen.findByText('Pending triage')).toBeVisible()
  expect(screen.getByText('Not yet assigned')).toBeVisible()
  expect(screen.getByText(/will be reviewed before it is routed/i)).toBeVisible()
})

it('links server validation errors to the fields and preserves the draft', async () => {
  vi.mocked(createServiceRequest).mockRejectedValueOnce(new ApiError(400, {
    title: ['Invalid title'], description: ['Invalid description'],
  }))
  const { user, title, description, submit } = await fillForm()
  await user.click(submit)
  expect(await screen.findByRole('alert')).toHaveTextContent(/highlighted fields/i)
  expect(title).toHaveAccessibleDescription(/enter a valid title/i)
  expect(description).toHaveAccessibleDescription(/enter a valid description/i)
  expect(title).toHaveValue(request.title)
  expect(description).toHaveValue(request.description)
})

it.each([403, 404])('shows lost submission access for HTTP %i', async status => {
  vi.mocked(createServiceRequest).mockRejectedValueOnce(new ApiError(status, null))
  const { user, submit } = await fillForm()
  await user.click(submit)
  expect(await screen.findByRole('alert')).toHaveTextContent(/no longer have access/i)
  expect(screen.queryByRole('heading', { name: 'Request submitted' })).not.toBeInTheDocument()
})

it('starts with a clean form when submitting another request', async () => {
  vi.mocked(createServiceRequest).mockResolvedValueOnce({
    ...submitted, service: 1, service_name: 'Network support',
    assigned_team: 2, assigned_team_name: 'ISSD', current_status: 'QUEUED',
  })
  const { user, submit } = await fillForm()
  await user.click(submit)
  await user.click(await screen.findByRole('button', { name: 'Submit another request' }))
  expect(screen.getByRole('textbox', { name: 'Title' })).toHaveValue('')
  expect(screen.getByRole('textbox', { name: 'Description' })).toHaveValue('')
  expect(screen.queryByText(submitted.reference)).not.toBeInTheDocument()
  expect(createServiceRequest).toHaveBeenCalledTimes(1)
})
