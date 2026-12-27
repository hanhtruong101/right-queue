import { expect, type Page } from '@playwright/test'

export async function submitLogin(page: Page, password: string) {
  await page.goto('/sign-in')
  await page.getByLabel('Username').fill('e2e_requester')
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
}

export async function signIn(page: Page) {
  const password = process.env.E2E_REQUESTER_PASSWORD
  if (!password) throw new Error('Load backend/load-e2e-env.ps1 before running this test.')
  await submitLogin(page, password)
  await expect(page).toHaveURL('/dashboard')
}

export async function submitFontysRequest(page: Page, title: string, description: string) {
  await signIn(page)
  await organization(page, 'fontys-e2e').getByRole('link', { name: 'Submit a request' }).click()
  await page.getByLabel('Title').fill(title)
  await page.getByLabel('Description').fill(description)
  await page.getByRole('button', { name: 'Submit request' }).click()
  await page.getByRole('link', { name: 'View my requests' }).click()
  return historyTicket(page, title)
}

export function organization(page: Page, slug: string) {
  return page.getByRole('listitem').filter({
    has: page.getByText(slug, { exact: true }),
  })
}

export function historyTicket(page: Page, title: string) {
  return page.getByRole('region', { name: 'Your request history' })
    .getByRole('listitem')
    .filter({ has: page.getByRole('heading', { name: title, exact: true }) })
}
