import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import { login } from '../../src/features/authentication/api/authApi'
import SignInPage from '../../src/features/authentication/pages/SignInPage'
import { ApiError } from '../../src/services/apiClient'
import { renderPage, requester } from './renderPage'

it('shows a credentials error and lets the user sign in on a second attempt', async () => {
  vi.mocked(login)
    .mockRejectedValueOnce(new ApiError(400, null))
    .mockResolvedValueOnce(requester)
  const user = userEvent.setup()
  renderPage(<SignInPage />, '/sign-in')

  const username = await screen.findByRole('textbox', { name: 'Username' })
  const password = screen.getByLabelText('Password')
  const submit = screen.getByRole('button', { name: 'Sign in' })
  await user.type(username, requester.username)
  await user.type(password, 'wrong-password')
  await user.click(submit)

  expect(await screen.findByRole('alert')).toHaveTextContent('The username or password is incorrect.')
  expect(username).toHaveValue(requester.username)
  expect(password).toHaveValue('')
  expect(submit).toBeEnabled()

  await user.type(password, 'correct-password')
  await user.click(submit)
  expect(login).toHaveBeenNthCalledWith(2, { username: requester.username, password: 'correct-password' })
  expect(await screen.findByRole('heading', { name: 'Dashboard' })).toBeVisible()
})

it('shows a connection error instead of blaming credentials when sign-in is unavailable', async () => {
  vi.mocked(login).mockRejectedValueOnce(new ApiError(503, null))
  const user = userEvent.setup()
  renderPage(<SignInPage />, '/sign-in')
  await user.type(await screen.findByRole('textbox', { name: 'Username' }), requester.username)
  const password = screen.getByLabelText('Password')
  await user.type(password, 'test-only')
  await user.click(screen.getByRole('button', { name: 'Sign in' }))
  expect(await screen.findByRole('alert')).toHaveTextContent(/check your connection/i)
  expect(password).toHaveValue('')
  expect(screen.getByRole('button', { name: 'Sign in' })).toBeEnabled()
})
