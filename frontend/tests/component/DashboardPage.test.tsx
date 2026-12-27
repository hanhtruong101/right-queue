import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Link, MemoryRouter, Route, Routes } from 'react-router-dom'
import { expect, it, vi } from 'vitest'
import { getCurrentUser, logout } from '../../src/features/authentication/api/authApi'
import { AuthProvider } from '../../src/features/authentication/context/AuthProvider'
import DashboardPage from '../../src/features/dashboard/pages/DashboardPage'
import ProtectedRoute from '../../src/routes/ProtectedRoute'
import { requester } from './renderPage'

function openDashboard() {
  render(
    <MemoryRouter initialEntries={['/dashboard']}>
      <AuthProvider>
        <Link to="/dashboard">Return to dashboard</Link>
        <Routes>
          <Route path="/dashboard" element={<ProtectedRoute><DashboardPage /></ProtectedRoute>} />
          <Route path="/sign-in" element={<h1>Sign in</h1>} />
          <Route path="/" element={<h1>Home</h1>} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>,
  )
}

it('redirects a visitor without a session away from the protected dashboard', async () => {
  vi.mocked(getCurrentUser).mockRejectedValueOnce(new Error('No session'))
  openDashboard()
  expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeVisible()
  expect(screen.queryByRole('button', { name: 'Sign out' })).not.toBeInTheDocument()
})

it('lists only the organizations in the session and links to their own requests', async () => {
  vi.mocked(getCurrentUser).mockResolvedValueOnce({
    ...requester,
    memberships: [
      ...requester.memberships,
      { organization_name: 'Campus', organization_slug: 'campus', roles: ['REQUESTER'] },
    ],
  })
  openDashboard()
  const section = within(await screen.findByRole('region', { name: 'Organizations' }))
  const names = section.getAllByRole('heading', { level: 3 }).map(el => el.textContent)
  expect(names.sort()).toEqual(['Campus', 'Fontys'])
  const links = section.getAllByRole('link', { name: 'My requests' })
  expect(links.map(link => link.getAttribute('href')).sort()).toEqual([
    '/organizations/campus/requests',
    '/organizations/fontys/requests',
  ])
})

it('clears the session on sign-out and prevents returning to the dashboard', async () => {
  const user = userEvent.setup()
  vi.mocked(getCurrentUser).mockResolvedValueOnce(requester)
  vi.mocked(logout).mockResolvedValueOnce(undefined)
  openDashboard()
  await user.click(await screen.findByRole('button', { name: 'Sign out' }))
  expect(logout).toHaveBeenCalledTimes(1)
  expect(screen.queryByRole('button', { name: 'Sign out' })).not.toBeInTheDocument()
  await user.click(await screen.findByRole('link', { name: 'Return to dashboard' }))
  expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeVisible()
})

it('offers no organization actions when the user has no active memberships', async () => {
  vi.mocked(getCurrentUser).mockResolvedValueOnce({ ...requester, memberships: [] })
  openDashboard()
  expect(await screen.findByText('No active organization memberships')).toBeVisible()
  expect(screen.queryByRole('link', { name: 'Submit a request' })).not.toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'My requests' })).not.toBeInTheDocument()
})

it('keeps the dashboard available and allows retry when logout fails', async () => {
  const user = userEvent.setup()
  vi.mocked(getCurrentUser).mockResolvedValueOnce(requester)
  vi.mocked(logout).mockRejectedValueOnce(new Error('Offline'))
  openDashboard()
  await user.click(await screen.findByRole('button', { name: 'Sign out' }))
  expect(await screen.findByRole('alert')).toHaveTextContent(/you are still signed in/i)
  expect(screen.getByRole('heading', { name: 'Fontys' })).toBeVisible()
  expect(screen.getByRole('button', { name: 'Sign out' })).toBeEnabled()
})
