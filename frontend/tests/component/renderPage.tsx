import { render } from '@testing-library/react'
import type { ReactElement } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { vi } from 'vitest'
import { getCurrentUser } from '../../src/features/authentication/api/authApi'
import { AuthProvider } from '../../src/features/authentication/context/AuthProvider'
import type { CurrentUser } from '../../src/features/authentication/types'

export const requester: CurrentUser = {
  id: 1,
  username: 'student',
  email: 'student@example.com',
  first_name: 'Test',
  last_name: 'Student',
  memberships: [
    { organization_slug: 'fontys', organization_name: 'Fontys', roles: ['REQUESTER'] },
  ],
}

export function renderPage(page: ReactElement, path: string) {
  if (path === '/sign-in') {
    vi.mocked(getCurrentUser).mockRejectedValueOnce(new Error('No session'))
  } else {
    vi.mocked(getCurrentUser).mockResolvedValueOnce(requester)
  }

  render(
    <MemoryRouter initialEntries={[path.replace(':organizationSlug', 'fontys')]}>
      <AuthProvider>
        <Routes>
          <Route path={path} element={page} />
          <Route path="/dashboard" element={<h1>Dashboard</h1>} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>,
  )
}
