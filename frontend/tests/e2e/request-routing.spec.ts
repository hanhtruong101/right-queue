import { randomUUID } from 'node:crypto'
import { expect, test } from '@playwright/test'

test('a requester sees their Wi-Fi ticket queued for ISSD', async ({ page }) => {
  const password = process.env.E2E_REQUESTER_PASSWORD
  if (!password) throw new Error('Load backend/load-e2e-env.ps1 before running this test.')

  await page.goto('/sign-in')
  await page.getByLabel('Username').fill('e2e_requester')
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()

  const organization = page.getByRole('listitem').filter({
    has: page.getByText('fontys-e2e', { exact: true }),
  })
  await organization.getByRole('link', { name: 'Submit a request' }).click()

  const title = 'Wi-Fi ' + randomUUID()
  await page.getByLabel('Title').fill(title)
  await page.getByLabel('Description').fill('I cannot connect to the campus network.')
  await page.getByRole('button', { name: 'Submit request' }).click()
  await page.getByRole('link', { name: 'View my requests' }).click()

  const ticket = page.getByRole('region', { name: 'Your request history' })
    .getByRole('listitem')
    .filter({ has: page.getByRole('heading', { name: title, exact: true }) })
  await expect(ticket.getByText('ISSD', { exact: true })).toBeVisible()
  await expect(ticket.getByText('Queued', { exact: true })).toBeVisible()
})
