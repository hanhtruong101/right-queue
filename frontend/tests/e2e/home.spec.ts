import { expect, test } from '@playwright/test'

test('the RightQueue landing page opens', async ({ page }) => {
  await page.goto('/')

  await expect(
    page.getByRole('heading', { name: 'Find the right team. First time.' }),
  ).toBeVisible()
})