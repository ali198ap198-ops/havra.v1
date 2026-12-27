// Meddelanden: the office writes to a technician, who sees the badge on the
// phone, reads and answers; nobody else can read it.
import { expect, test } from '@playwright/test'
import { PHONE, apiGet, signIn } from './helpers.ts'

test('kontoret skriver till teknikern, som svarar från telefonen', async ({ browser }) => {
  const office = await signIn(browser, 'kontor@demo.se', { viewport: { width: 1280, height: 900 } })
  await office.page.goto('/meddelanden')
  await office.page.getByRole('link', { name: /^Sara/ }).click()
  await office.page.getByLabel('Meddelande', { exact: true }).fill('Kan du ta Lindqvist i morgon?')
  await office.page.keyboard.press('Enter')
  await expect(office.page.getByRole('log')).toContainText('Kan du ta Lindqvist i morgon?')

  const { context, page } = await signIn(browser, 'sara@demo.se', PHONE)
  const tab = page.getByRole('navigation', { name: 'Sidor' }).getByRole('link', { name: /Meddelanden/ })
  await expect(tab.getByLabel(/olästa/)).toBeVisible()
  await tab.click()
  await page.getByRole('link', { name: /^Kontor/ }).click()
  await expect(page.getByRole('log')).toContainText('Kan du ta Lindqvist i morgon?')
  await page.getByLabel('Meddelande', { exact: true }).fill('Ja, efter lunch.')
  await page.getByRole('button', { name: 'Skicka' }).click()
  await expect(page.getByRole('log')).toContainText('Ja, efter lunch.')
  await context.close()
  await office.context.close()

  // Between the two of them only.
  expect(JSON.stringify(await apiGet('patrik@demo.se', '/workshop/staff-messages'))).not.toContain('Lindqvist i morgon')
})
