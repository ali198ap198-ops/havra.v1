// The article list and the article card: a taken number or barcode shows
// before anything is saved, a new article is found on its barcode, and the
// way back from the card keeps the search.
import { expect, test } from '@playwright/test'
import { signIn } from './helpers.ts'

test('lagret lägger upp en artikel utan dubbletter och hittar den på streckkoden', async ({ browser }) => {
  const { context, page } = await signIn(browser, 'lager@demo.se', { viewport: { width: 1280, height: 900 } })
  await page.goto('/lager/artiklar?ny=1')
  const form = page.getByRole('form', { name: 'Ny artikel' })
  const create = form.getByRole('button', { name: 'Skapa artikel' })

  await form.getByLabel('Artikelnummer').fill('40-0599')
  await form.getByLabel('Namn').fill('Testmutter')
  await expect(form.getByText('Artikelnumret 40-0599 finns redan')).toBeVisible()
  await expect(create).toBeDisabled()

  const number = `T-${Date.now()}`
  await form.getByLabel('Artikelnummer').fill(number)
  await form.getByLabel('Streckkod (valfri)').fill('7350012405991')
  await expect(form.getByText(/7350012405991 är redan en streckkod för 40-0599/)).toBeVisible()
  await expect(create).toBeDisabled()

  // A hand scanner ends with Enter: that does not send the form.
  await form.getByLabel('Streckkod (valfri)').fill(`K${number}`)
  await form.getByLabel('Streckkod (valfri)').press('Enter')
  await form.getByLabel('Startsaldo (st)').fill('7')
  await create.click()
  await expect(form.getByText(`Artikel ${number} skapades med saldo 7 st`)).toBeVisible()

  await page.getByLabel('Sök artiklar').fill(`K${number}`)
  const rows = page.locator('.parts-table tbody tr')
  await expect(rows).toHaveCount(1)
  await rows.getByRole('link', { name: new RegExp(number) }).click()

  const card = page.getByRole('region', { name: `Artikelkort för ${number}` })
  await expect(card.locator('.part-card-stock')).toContainText('7 st')
  await card.getByRole('tab', { name: 'Uppgifter och priser' }).click()
  await card.getByLabel(/^Miniminivå/).fill('9')
  await card.getByRole('button', { name: 'Spara ändringar' }).click()
  await expect(card.getByText('Under minimum (9 st)')).toBeVisible()

  await card.getByRole('button', { name: 'Alla artiklar' }).click()
  await expect(page.getByLabel('Sök artiklar')).toHaveValue(`K${number}`)
  await page.getByLabel('Sök artiklar').fill('')
  await page.getByRole('button', { name: /^Slut eller under minimum/ }).click()
  await expect(page.locator('.parts-table')).toContainText(number)
  await context.close()
})
