// Kemikalieregistret: nothing is said about hazards before somebody has
// read the safety data sheet, and a technician reads but changes nothing.
import { expect, test } from '@playwright/test'
import { signIn } from './helpers.ts'

const sheet = (text: string, name: string) => ({
  name, mimeType: 'application/pdf', buffer: Buffer.from(`%PDF-1.4\n${text}\n%%EOF\n`),
})

test('en kemikalie får sitt blad och det läses av en person', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'lager@demo.se', { viewport: { width: 1280, height: 900 } })
  await page.goto('/lager/kemikalier')
  await page.getByRole('button', { name: 'Lägg till kemikalie' }).click()
  const form = page.locator('form', { has: page.getByRole('heading', { name: 'Lägg till kemikalie' }) })
  await form.getByRole('searchbox').fill('20-1001')
  await form.getByRole('button', { name: /20-1001/ }).click()
  await form.getByLabel('Tillverkare').fill('Exempelkemi AB')
  await form.getByRole('button', { name: 'Lägg till', exact: true }).click()

  const card = page.getByRole('region', { name: /Kemikalie Bromsvätska/ })
  await expect(card.getByText('Saknar säkerhetsdatablad')).toBeVisible()
  await expect(card.getByText(/Appen kan inte säga något om farorna/)).toBeVisible()
  await card.getByRole('button', { name: 'Ladda upp säkerhetsdatablad' }).click()
  await card.getByLabel(/Säkerhetsdatablad \(PDF/).setInputFiles(sheet('ett', 'bromsvatska.pdf'))
  await card.getByLabel('Datum som står i bladet').fill('2026-01-15')
  await card.getByLabel('Hämtat från').fill('Tillverkarens webbplats')
  await card.getByRole('button', { name: 'Ladda upp', exact: true }).click()
  await expect(card.getByText('Nytt blad att läsa')).toBeVisible()

  await card.getByRole('button', { name: 'Skriv in från bladet' }).click()
  await card.getByLabel(/^Skadlig/).check()
  await card.getByLabel('Skyddsutrustning').fill('Handskar enligt avsnitt 8')
  await expect(card.getByRole('button', { name: 'Spara', exact: true })).toBeDisabled()
  await card.getByLabel(/Jag har läst bladet/).check()
  await card.getByRole('button', { name: 'Spara', exact: true }).click()
  await expect(card.getByText('Handskar enligt avsnitt 8')).toBeVisible()
  await expect(card.getByText('Nytt blad att läsa')).toBeHidden()
  const saved = page.waitForEvent('download')
  await card.getByRole('button', { name: 'bromsvatska.pdf' }).click()
  expect((await saved).suggestedFilename()).toBe('bromsvatska.pdf')
  await context.close()

  const tech = await signIn(browser, 'patrik@demo.se', { viewport: { width: 390, height: 844 } })
  await tech.page.goto('/lager/kemikalier')
  await tech.page.getByRole('button', { name: /Bromsvätska/ }).click()
  await expect(tech.page.getByText('Handskar enligt avsnitt 8')).toBeVisible()
  await expect(tech.page.getByRole('button', { name: 'Skriv in från bladet' })).toBeHidden()
  await tech.context.close()
})
