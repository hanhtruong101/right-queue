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
