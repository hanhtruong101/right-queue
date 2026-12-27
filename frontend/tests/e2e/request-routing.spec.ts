import { randomUUID } from 'node:crypto'
import { expect, test } from '@playwright/test'
import { submitFontysRequest } from './requester'

test('a requester sees their Wi-Fi ticket queued for ISSD', async ({ page }) => {
  const ticket = await submitFontysRequest(
    page,
    'Wi-Fi ' + randomUUID(),
    'I cannot connect to the campus network.',
  )
  await expect(ticket.getByText('ISSD', { exact: true })).toBeVisible()
  await expect(ticket.getByText('Queued', { exact: true })).toBeVisible()
})
