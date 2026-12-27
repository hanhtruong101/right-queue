import { randomUUID } from 'node:crypto'
import { expect, test } from '@playwright/test'
import { historyTicket, organization, signIn, submitFontysRequest, submitLogin } from './requester'

test('invalid login keeps the requester out of the dashboard', async ({ page }) => {
  await submitLogin(page, randomUUID())
  await expect(page.getByRole('alert')).toHaveText('The username or password is incorrect.')
  await expect(page.getByLabel('Password')).toHaveValue('')
  await page.goto('/dashboard')
  await expect(page).toHaveURL(/\/sign-in(?:\?.*)?$/)
})

test('an unmatched request awaits manual triage without a team', async ({ page }) => {
  const ticket = await submitFontysRequest(
    page,
    'Unclassified ' + randomUUID(),
    'Please review this unfamiliar situation.',
  )
  await expect(ticket.getByText('Pending triage', { exact: true })).toBeVisible()
  await expect(ticket.getByText('Not assigned yet', { exact: true })).toBeVisible()
})

test('My Requests isolates requesters and organizations', async ({ page }) => {
  await signIn(page)
  const fontys = 'E2E Fontys personal ticket'
  const campus = 'E2E Campus personal ticket'
  await organization(page, 'fontys-e2e').getByRole('link', { name: 'My requests' }).click()
  await expect(historyTicket(page, fontys)).toBeVisible()
  await expect(historyTicket(page, 'E2E Fontys private ticket')).toHaveCount(0)
  await expect(historyTicket(page, campus)).toHaveCount(0)

  await page.goto('/dashboard')
  await organization(page, 'campus-e2e').getByRole('link', { name: 'My requests' }).click()
  await expect(historyTicket(page, campus)).toBeVisible()
  await expect(historyTicket(page, fontys)).toHaveCount(0)

  await page.goto('/organizations/restricted-e2e/requests')
  await expect(page.getByRole('alert')).toHaveText(
    'You do not have an active membership in this organization.',
  )
  // The UI skips this API call for non-members. Check server enforcement with the same session.
  const response = await page.request.get('http://localhost:8000/api/organizations/restricted-e2e/requests/')
  expect(response.status()).toBe(403)
  expect(await response.json()).toMatchObject({ detail: 'You are not an active member of this organization' })
})
